// One local OpenClaw protocol 4 request. Use Node's built-in WebSocket and
// Ed25519 support without loading the CLI, channel plugins or any packages.
import { createPublicKey, randomUUID, sign } from "node:crypto";
import { readFileSync, writeSync } from "node:fs";
import { join } from "node:path";

const read = path => JSON.parse(readFileSync(path, "utf8"));
const finish = result => {
  writeSync(1, JSON.stringify(result));
  process.exit(0);
};

function connectParams(home, nonce) {
  const identity = read(join(home, "identity/device.json"));
  const auth = read(join(home, "identity/device-auth.json"));
  const token = auth.tokens.operator.token;
  if (!nonce || !token || identity.deviceId !== auth.deviceId) {
    throw new Error("device unavailable");
  }
  const client = { id: "cli", mode: "cli", version: "clawock", platform: process.platform };
  const role = "operator";
  const scopes = ["operator.write"];
  const signedAt = Date.now();
  // OpenClaw buildDeviceAuthPayloadV3 signs the challenge and requested scopes.
  const data = ["v3", identity.deviceId, client.id, client.mode, role,
    scopes.join(","), signedAt, token, nonce, client.platform, ""].join("|");
  const device = {
    id: identity.deviceId, nonce, signedAt,
    publicKey: createPublicKey(identity.publicKeyPem).export({ format: "jwk" }).x,
    signature: sign(null, Buffer.from(data), identity.privateKeyPem).toString("base64url"),
  };
  return { minProtocol: 4, maxProtocol: 4, client, role, scopes, device,
    auth: { token, deviceToken: token } };
}

function run() {
  const { home, config, params } = read(0);
  const gateway = read(config).gateway;
  const port = Number(process.env.OPENCLAW_GATEWAY_PORT || gateway.port || 18789);
  if (gateway.mode !== "local" || gateway.tls?.enabled || process.env.OPENCLAW_GATEWAY_URL ||
      !Number.isInteger(port) || port < 1 || port > 65535) {
    finish({ fallback: "unsupported_config" });
  }
  const ws = new WebSocket("ws://127.0.0.1:" + port);
  let phase = "challenge";
  const timer = setTimeout(() => finish({ fallback: "handshake_timeout" }), 5000);
  ws.onerror = ws.onclose = () => finish({ error: "disconnected" });
  ws.onmessage = event => {
    try {
      const frame = JSON.parse(event.data);
      if (phase === "challenge" && frame.event === "connect.challenge") {
        phase = "connect";
        ws.send(JSON.stringify({ type: "req", id: phase, method: phase,
          params: connectParams(home, frame.payload.nonce) }));
      } else if (frame.type === "res" && frame.id === phase && phase === "connect") {
        if (!frame.ok || !frame.payload?.features?.methods?.includes("send")) {
          finish({ fallback: "connect_rejected" });
        }
        const request = JSON.stringify({ type: "req", id: "send", method: "send",
          params: { ...params, idempotencyKey: randomUUID() } });
        clearTimeout(timer);
        phase = "send";
        // Synchronous pipe barrier. Even on kill/timeout the parent knows
        // whether it can safely fall back to the CLI.
        writeSync(1, "submitted\n");
        ws.send(request);
      } else if (phase === "send" && frame.type === "res" && frame.id === phase) {
        finish({ ok: frame.ok, messageId: frame.payload?.messageId,
          code: frame.error?.code, reason: frame.error?.message?.slice(0, 400) });
      }
    } catch {
      finish({ error: "protocol" });
    }
  };
}

try {
  run();
} catch {
  finish({ fallback: "unavailable" });
}
