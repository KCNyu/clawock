"""Report transport parity at the provider, notification and slot boundaries."""
import json
import subprocess

import pytest

from clawock.automation import delivery_receipts as receipts
from clawock.harness import _watchdog_common as common
from clawock.harness import report_postflight as report
from clawock.providers import gateway_send, notifications, wechat_allowance
from clawock.providers.delivery import OpenClawDelivery


@pytest.fixture
def desk(monkeypatch, tmp_path):
    calls, logs, ledger = [], [], []
    monkeypatch.setattr(report, "TMP", tmp_path)
    monkeypatch.setattr(report, "resolve_wechat_target",
                        lambda market: ("openclaw-weixin", "peer", "account"))
    monkeypatch.setattr(common, "telegram_target", lambda: "42")
    monkeypatch.setattr(common, "log", logs.append)
    monkeypatch.setattr(wechat_allowance, "annotate", lambda to, msg, **kw: (msg + "!",))
    monkeypatch.setattr(wechat_allowance, "record",
                        lambda to, msg, ok, **kw: ledger.append((msg, ok)))
    monkeypatch.setattr(notifications, "gateway_ready", lambda **kw: True)
    monkeypatch.setattr(notifications.time, "sleep", lambda seconds: None)
    monkeypatch.delenv("CLAWOCK_REPORT_TRANSPORT", raising=False)

    def cli(self, cmd):
        calls.append(("cli", cmd[cmd.index("--channel") + 1], cmd[cmd.index("-m") + 1]))
        return 0, '{"messageId": "123"}'

    def gateway(params, timeout):
        calls.append(("rpc", params["channel"], params["message"]))
        if params["channel"] == "openclaw-weixin":
            assert params["accountId"] == "account" and params["to"] == "peer"
        return (0, '{"messageId": "123"}'), None

    monkeypatch.setattr(OpenClawDelivery, "_run", cli)
    monkeypatch.setattr(gateway_send, "send_local", gateway)
    monkeypatch.delenv("CLAWOCK_DELIVERY_DISABLED", raising=False)
    return calls, logs, ledger


def deliver(tmp_path, date):
    slot = dict(market="us", phase="open", date=date)
    claim = receipts.claim_path(tmp_path, "report", **slot)
    assert common.claim_send(claim)[0]
    assert not common.claim_send(claim)[0]
    report.deliver_wechat("us", "open", date, "", "正文", claim_path=claim)
    return receipts.read_receipt(receipts.receipt_path(tmp_path, "report", **slot))


def test_report_parity_and_late_claim(desk, tmp_path, monkeypatch):
    calls, logs, ledger = desk
    probes = []
    monkeypatch.setattr(notifications, "gateway_ready", lambda **kw: probes.append(kw) or True)
    fast = deliver(tmp_path, "2026-12-01")
    assert len(probes) == 1
    assert deliver(tmp_path, "2026-12-01") == fast
    monkeypatch.setenv("CLAWOCK_REPORT_TRANSPORT", "cli")
    old = deliver(tmp_path, "2026-12-02")
    assert fast.pop("ts") and old.pop("ts")
    assert fast == old and receipts.channels(fast) == (True, True)
    assert sorted(calls) == sorted((path, channel, body) for path in ("rpc", "cli")
                                   for channel, body in [("openclaw-weixin", "正文!"),
                                                         ("telegram", "正文")])
    assert ledger == [("正文!", True)] * 2
    assert [row["message_id"] for row in logs if row["action"] == "telegram-cosend"] == ["123"] * 2


def test_wechat_failure_does_not_replay_telegram(desk, monkeypatch, tmp_path):
    calls, logs, ledger = desk
    send = gateway_send.send_local

    def fail_wechat(params, timeout):
        result = send(params, timeout)
        if params["channel"] == "openclaw-weixin":
            return (1, "ret=-2"), None
        return result

    monkeypatch.setattr(gateway_send, "send_local", fail_wechat)
    receipt = deliver(tmp_path, "2026-12-03")
    assert receipts.channels(receipt) == (False, True)
    assert receipts.recorded_wechat_body(receipt) == "正文"
    assert ledger == [("正文!", False)]
    assert calls.count(("rpc", "openclaw-weixin", "正文!")) == 2
    assert calls.count(("rpc", "telegram", "正文")) == 1
    assert len(calls) == 3


@pytest.mark.parametrize("ready", [True, False])
def test_fallback_once_and_respect_wechat_only(desk, monkeypatch, tmp_path, ready):
    calls, logs, ledger = desk
    monkeypatch.setitem(receipts.CHANNELS, "report", ("wechat",))
    monkeypatch.setattr(notifications, "gateway_ready", lambda **kw: ready)
    monkeypatch.setattr(gateway_send, "send_local", lambda *args: (None, "handshake_timeout"))
    assert receipts.channels(deliver(tmp_path, "2026-12-04")) == (True, False)
    assert calls == [("cli", "openclaw-weixin", "正文!")]
    assert ledger == [("正文!", True)]
    assert [row["count"] for row in logs if row["action"] == "report-gateway-fallback"] == [1]


@pytest.mark.parametrize("output, expected", [
    (b'{"fallback":"handshake_timeout"}', "cli"),
    (b'submitted\n{"ok":false,"code":"INVALID_REQUEST","reason":"invalid send params: x"}', "cli"),
    (b'submitted\n{"ok":true,"messageId":123}', "confirmed"),
    (b'submitted\n{"ok":false,"reason":"refused"}', "failed"),
    (b'submitted\n{"error":"disconnected"}', "unknown"),
    (b'submitted\n', "unknown"),
    (None, "unknown"),
])
def test_wire_outcome(monkeypatch, output, expected):
    def run(cmd, **kwargs):
        if output is None:
            raise subprocess.TimeoutExpired(cmd, 60)
        return subprocess.CompletedProcess(cmd, 0, stdout=output)

    calls = []
    monkeypatch.setattr(gateway_send.subprocess, "run", run)
    monkeypatch.delenv("CLAWOCK_DELIVERY_DISABLED", raising=False)
    provider = OpenClawDelivery(runner=lambda cmd: (calls.append(cmd) or (0, "ok")),
                                gateway_fallback=calls.append)
    result = provider.send("telegram", "42", "body")
    if expected == "cli":
        assert len(calls) == 2 and calls[1][1:3] == ["message", "send"]
    else:
        assert not calls and result.status == expected
        if expected == "confirmed":
            assert result.receipt == "123"


def test_node_client_signs_challenge_and_submits_once(tmp_path, monkeypatch):
    """Exercise the installed helper with an in-process mock WebSocket and ephemeral key."""
    import shutil
    if not shutil.which("node"):
        pytest.skip("OpenClaw runtime unavailable")
    mock = tmp_path / "gateway.cjs"
    mock.write_text("""
const crypto = require("node:crypto");
const fs = require("node:fs");
const home = process.env.CLAWOCK_OPENCLAW_HOME;
const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
fs.mkdirSync(home + "/identity");
fs.writeFileSync(home + "/identity/device.json", JSON.stringify({
  deviceId: "fixture", publicKeyPem: publicKey.export({format:"pem",type:"spki"}),
  privateKeyPem: privateKey.export({format:"pem",type:"pkcs8"})
}));
fs.writeFileSync(home + "/identity/device-auth.json", JSON.stringify({
  deviceId:"fixture", tokens:{operator:{token:"fixture"}}
}));
global.WebSocket = class {
  constructor(url) {
    if (url !== "ws://127.0.0.1:18789") throw Error();
    queueMicrotask(() => this.receive({event:"connect.challenge",payload:{nonce:"challenge"}}));
  }
  receive(frame) { this.onmessage({data:JSON.stringify(frame)}); }
  send(text) {
    const {id, method, params} = JSON.parse(text);
    if (method === "connect") {
      const data = ["v3","fixture","cli","cli","operator","operator.write",
        params.device.signedAt,"fixture","challenge",process.platform,""].join("|");
      if (!crypto.verify(null,Buffer.from(data),publicKey,
          Buffer.from(params.device.signature,"base64url"))) throw Error();
      const ack = {type:"res",id,ok:true,payload:{features:{methods:["send"]}}};
      this.receive(ack);
      this.receive(ack);
    } else {
      fs.appendFileSync(home + "/sent",text+"\\n");
      queueMicrotask(() => this.receive({type:"res",id,ok:true,payload:{messageId:"42"}}));
    }
  }
};
""")
    monkeypatch.setenv("NODE_OPTIONS", f'--require="{mock}"')
    monkeypatch.setenv("CLAWOCK_OPENCLAW_HOME", str(tmp_path))
    for key in ("OPENCLAW_CONFIG_PATH", "OPENCLAW_GATEWAY_PORT", "OPENCLAW_GATEWAY_URL"):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "openclaw.json").write_text('{"gateway":{"mode":"local"}}')
    params = {"channel": "openclaw-weixin", "to": "peer", "message": "正文", "accountId": "a"}
    assert gateway_send.send_local(params, 5) == ((0, '{"messageId": "42"}'), None)
    request = json.loads((tmp_path / "sent").read_text())
    assert request["method"] == "send" and request["params"].pop("idempotencyKey")
    assert request["params"] == params


def test_cli_retry_stays_on_cli(desk, monkeypatch):
    calls, logs, _ = desk

    def unavailable(params, timeout):
        calls.append("gateway")
        return None, "connect_rejected"

    def refuse(self, cmd):
        calls.append("cli")
        return 1, "refused"

    monkeypatch.setattr(gateway_send, "send_local", unavailable)
    monkeypatch.setattr(OpenClawDelivery, "_run", refuse)
    notifier = notifications.Notifier(tag="test", log=logs.append, report_gateway=True)
    result = notifier.send(notifications.Recipient("telegram", "42"), "body")
    assert result.status == "failed" and calls == ["gateway", "cli", "cli"]
    assert sum(row.get("count", 0) for row in logs) == 1


@pytest.mark.parametrize("second, expected", [
    ("ok", "confirmed"), ("timeout", "unknown"), ("unavailable", "confirmed"),
])
def test_report_reconnect_only_before_submission(desk, monkeypatch, second, expected):
    calls, logs, _ = desk
    def gateway(params, timeout):
        calls.append("rpc")
        if calls.count("rpc") == 1 or second == "unavailable":
            return None, "handshake_timeout"
        if second == "timeout":
            raise subprocess.TimeoutExpired("gateway", timeout)
        return (0, '{"messageId": "123"}'), None

    monkeypatch.setattr(gateway_send, "send_local", gateway)
    notifier = notifications.Notifier(tag="test", log=logs.append, report_gateway=True)
    result = notifier.send(notifications.Recipient("telegram", "42"), "body")
    assert result.status == expected
    assert calls == ["rpc", "rpc"] + ([("cli", "telegram", "body")] if second == "unavailable" else [])
    assert sum(r["action"] == "report-gateway-reconnect" for r in logs) == 1


@pytest.mark.parametrize("reason, delay", [
    ("OutboundDeliveryError: Network request for 'sendMessage' failed!", 2),
    ("refused", 5),
])
def test_telegram_report_network_retry_only(desk, monkeypatch, reason, delay):
    calls, logs, _ = desk
    def gateway(params, timeout):
        calls.append("rpc")
        if len(calls) == 1:
            return (1, reason), None
        return (0, '{"messageId": "42"}'), None

    waits = []
    monkeypatch.setattr(gateway_send, "send_local", gateway)
    monkeypatch.setattr(notifications.time, "sleep", waits.append)
    notifier = notifications.Notifier(tag="test", log=logs.append, report_gateway=True)
    assert notifier.send(notifications.Recipient("telegram", "42"), "body").status == "confirmed"
    assert waits == [delay] and calls == ["rpc", "rpc"]
