// Offline probe for @tencent-weixin/openclaw-weixin 2.4.10.
// Only the monitor and cursor storage are loaded from a trusted local package.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import vm from "node:vm";

const plugin = process.argv[2];
const pkg = JSON.parse(fs.readFileSync(path.join(plugin, "package.json")));
assert.equal(pkg.name, "@tencent-weixin/openclaw-weixin");
assert.equal(pkg.version, "2.4.10");
const messages = ["A", "B", "C", "D", undefined].map(message_id => ({
  message_id, from_user_id: message_id === "D" ? "denied" : "peer", text: "identical",
}));
const quiet = () => {};
const log = { info: quiet, debug: quiet, error: quiet };

async function run(dir, mode, stop, trace) {
  const context = vm.createContext({});
  function load(name) {
    const file = path.join(plugin, "dist/src", name + ".js");
    return new vm.SourceTextModule(fs.readFileSync(file, "utf8"), { context });
  }
  const abort = new AbortController();
  const interrupt = point => {
    if (stop === point) {
      abort.abort();
      throw new Error(point);
    }
  };
  const storage = load("storage/sync-buf");
  const monitor = load("monitor/monitor");
  let calls = 0;
  const mocks = {
    "node:fs": { default: fs },
    "node:path": { default: path },
    "../auth/accounts.js": { deriveRawAccountId: quiet },
    "./state-dir.js": { resolveStateDir: () => dir },
    "../api/api.js": {
      classifyFetchError: quiet,
      getUpdates({ get_updates_buf: cursor }) {
        if (calls++) {
          abort.abort();
          return {};
        }
        trace.cursors.push(cursor);
        const msgs = cursor && mode === "advance" ? [] : messages;
        return { ret: 0, msgs, get_updates_buf: "next" };
      },
    },
    "../api/config-cache.js": { WeixinConfigManager: class { getForUser() { return {}; } } },
    "../api/session-guard.js": { STALE_TOKEN_ERRCODE: -14, pauseSession: quiet, getRemainingPauseMs: quiet },
    "../util/logger.js": { logger: { withAccount: () => log } },
    "../util/redact.js": { redactBody: quiet },
    "../messaging/process-message.js": {
      processOneMessage(msg) {
        // A stub authorization gate. Observe handler calls, not real gateway actions.
        if (msg.from_user_id === "denied") {
          trace.rejected++;
          return;
        }
        if (!msg.message_id) {
          trace.noId++;
          return;
        }
        trace.actions.push(msg.message_id);
        if (msg.message_id === "B") interrupt("unconfirmed");
        trace.confirmed.push(msg.message_id);
      },
    },
  };
  function link(name) {
    assert.ok(Object.hasOwn(mocks, name), name);
    const values = mocks[name];
    return new vm.SyntheticModule(Object.keys(values), function () {
      for (const [key, value] of Object.entries(values)) this.setExport(key, value);
    }, { context });
  }
  await storage.link(link);
  await storage.evaluate();
  mocks["../storage/sync-buf.js"] = {
    ...storage.namespace,
    saveGetUpdatesBuf(...args) {
      interrupt("before");
      storage.namespace.saveGetUpdatesBuf(...args);
      interrupt("after");
    },
  };
  await monitor.link(link);
  await monitor.evaluate();
  await monitor.namespace.monitorWeixinProvider({
    accountId: "fixture", channelRuntime: {}, abortSignal: abort.signal,
  });
}

for (const mode of ["advance", "repeat"]) {
  for (const stop of ["before", "after", "unconfirmed", "complete"]) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cursor-"));
    try {
      const trace = { cursors: [], actions: [], confirmed: [], rejected: 0, noId: 0 };
      await run(dir, mode, stop, trace);
      await run(dir, mode, null, trace);
      const replay = mode === "repeat" || stop === "before";
      const prefix = stop === "unconfirmed";
      const complete = stop === "complete";
      assert.deepEqual(trace.cursors, ["", stop === "before" ? "" : "next"]);
      assert.equal(trace.actions.join(""), (complete ? "ABC" : prefix ? "AB" : "") + (replay ? "ABC" : ""));
      assert.equal(trace.confirmed.join(""), (complete ? "ABC" : prefix ? "A" : "") + (replay ? "ABC" : ""));
      assert.equal(trace.rejected, Number(replay) + Number(complete));
      assert.equal(trace.noId, Number(replay) + Number(complete));
      console.log(JSON.stringify({ mode, stop, ...trace }));
    } finally {
      fs.rmSync(dir, { recursive: true });
    }
  }
}
