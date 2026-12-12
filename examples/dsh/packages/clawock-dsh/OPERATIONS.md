# dsh 0.3 RC deployment

Use Node ^24.22.3 or >=26.13.1. With profile peer installation disabled,
run `dsh plugin --profile web add @deepseek-ai/cordis@4.2.0` and repeat for
headless before running `ops/host/install_dsh_plugin.sh`. The protocol also
needs dsh-error, which the plugin includes. Verify the tarball imports in
each profile and exercise the Remote service before restarting.

## Optional private Telegram connection

Keep a single persistent web owner. Do not start a second IM client under
the same DSH_HOME. The adapter uses MTProto, independent of Bot API webhooks.
Store the bot token in a root-only 0600 file at
`/root/.dsh/secrets/dshwock-telegram-token`. A service launcher should read
it into DSH_TELEGRAM_BOT_TOKEN with tracing disabled and exec the web host.
Never put the value on a command line or dump resolved config.

Install the 0.3.0-rc.1 dsh IM bundle and dsh-im-telegram-store, plus
@deepseek-ai/cordis-plugin-im-adapter-telegram 4.0.1. The bundle supplies
the host, not the Telegram account. In the private web cordis.patch.yml
mount these entries under the same HTTP isolation as the IM host after
credentials and storageDomain are available.

```yaml
- id: im-telegram-store
  name: '@deepseek-ai/dsh-im-telegram-store'
- id: im-telegram
  name: '@deepseek-ai/cordis-plugin-im-adapter-telegram'
  config:
    account:
      type: bot
      token: !!js process.env.DSH_TELEGRAM_BOT_TOKEN
```

Configure the local policy plugin on web only. Its ctx.im.sources.provide
rule must match the adapter bot id, a single verified private chat in chats
and its verified owner in users. Reject missing IDs before registering.
Use writable true, store addressed, and dispatch with agentPreset, provider,
model and absolute cwd. Restrict tools to im_reply. Without dispatch the
message is ignored. Test a direct message and explicit im_reply, verify an
unlisted sender creates no message, then repeat after restart.

To roll back, stop the sole owner, restore the saved web patch, manifest
and lock, remove the token export and restore dependencies with a frozen
install before starting web. This removes the two new packages and any
new IM bundle. Retain the store. Removing im-telegram-store/bot-<id>
forces login and invalidates the old authorization cursors.
