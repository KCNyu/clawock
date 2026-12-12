# Models: one file

`config/models.toml` declares:

- **providers**: endpoint, protocol, timeouts. Credentials never live here.
- **models**: each model with its OpenClaw fields and its defaults (`params`, `runtime`).
- **chains**: which models each scenario uses, in order, plus that scenario's thinking level.
- **openclaw**: host-wide OpenClaw keys copied to the same path in `openclaw.json`
  (`agents.defaults.thinkingDefault`, `talk.consultThinkingLevel`).

Everything else is derived from it:

| Consumer | How it follows the file |
|---|---|
| Cron jobs | `config/cron-schedules.json` profiles select a chain. `clawock.scheduling.load_contract` resolves model, fallbacks, candidates and thinking |
| clawock's MiniMax client (`clawock.automation.llm`, also in GitHub Actions) | reads chain `clawock-llm` at import |
| OpenClaw (`~/.openclaw/openclaw.json`) | `ops/host/sync_models.py --apply` rewrites the owned sections: provider tables, `agents.defaults.models`, the chat chain, heartbeat, subagent model and thinking default, dreaming, every `[openclaw.*]` key |
| dsh profiles | the same command rewrites the MiniMax provider's `baseURL` and model list |

Common changes:

- **New model id**: edit `ref` under `[models.flash]`.
- **Different parameters**: edit the model's `params` or a provider alias's `alias_params`. A chain's `thinking` supplies the job default, and each candidate's model parameters take precedence.
- **Different model for one scenario**: edit `[chains.<name>].models`.

Back up `openclaw.json` before applying changes:

```
python3 ops/host/sync_models.py --apply           # OpenClaw + dsh on this host
python3 ops/host/sync_cron_payloads.py --apply    # if a cron chain changed
bash ops/host/restart_gateway.sh                   # no cron in flight; restart dsh if its profile changed
python3 ops/host/sync_models.py --effective       # chat chain, every cron job's model and last run, dsh ids
```

## Dream Diary fallback

`chains.dreaming` keeps MiniMax-M3.1-Flash first and uses Luna only after a
retryable model failure. Luna runs through the Codex login/runtime with its
per-model `thinking = "max"`; no OpenAI API key is required. Chat, ordinary
subagents and the memory-promotion cron keep their own chains.

The frozen fork implements `dreaming.fallbacks`. `sync_models.py` derives the
ordered fallback list and subagent allowlist from the registry. The fork retries
model-unavailable, rate-limit, quota, and selected transient server failures in
fresh sessions. Policy denials and genuinely running attempts stay visible.
Read the active chain using `sync_models.py --effective`.

## MiniMax thinking

Only `MiniMax-M3.1-Flash` is used (kcn, 2026-10-20). MiniMax's
[Anthropic API reference](https://platform.minimax.cn/docs/api-reference/text-anthropic-api)
is the authority for how it thinks:

| Request | M3.1-Flash |
|---|---|
| `thinking` omitted or `{"type": "adaptive"}` | thinks |
| `{"type": "disabled"}` | HTTP 400 (`requires adaptive thinking`) |
| `output_config.effort` | `low` / `medium` / `high` / `xhigh` / `max`; omitted = `max`; `none` is HTTP 400 |

So there are two knobs, and they are set in different places:

- **Level & effort in OpenClaw** (`/think`, `params.thinking`, a chain's `thinking`,
  `talk.consultThinkingLevel`): the frozen OpenClaw fork exposes M3.1-Flash's
  five native effort levels (`low` / `medium` / `high` / `xhigh` / `max`, plus
  backwards-compatible `off` → `low` and `adaptive` → `medium`) and emits
  `thinking: {"type": "adaptive"}` alongside explicit `output_config.effort`.
  `[models.flash]` sets `params.thinking = "medium"` and `params.maxTokens = 32768`
  so routine reports, intraday jobs, memory promotion, dreaming and
  subagents do not silently run at the endpoint's omitted-effort `max` default.
  Direct chat starts on `minimax-main` at `medium` with DeepSeek as fallback.
  Heartbeat uses `minimax-heartbeat` at `low`. Both aliases use the primary
  MiniMax credential and a 32,768-token output cap. The subagent chain sets a
  separate `medium` spawn default to prevent a parent session from passing down
  its own level. An explicit spawn thinking override still takes precedence.
  The pre-open brief uses `cron-brief`: both MiniMax candidates use
  `medium` and `maxTokens = 32768`. The two provider aliases send the same
  upstream model ID, with each alias reusing its corresponding routine hop's
  host API key. Luna keeps `max` as the final candidate of both chains.
  To roll back the aliases, deploy the registry and cron contract revert,
  restore the pre-change OpenClaw config, and reconcile cron payloads again.
- **Effort in clawock's direct client** (`clawock.automation.llm`): a thinking
  call sends `{"type": "adaptive"}` plus `output_config.effort` when the caller
  passes `thinking_effort` (`llm.MINIMAX_EFFORTS`); none means `max`. The
  off-host brief fallback passes `medium`; the weekly review asks for `high` to
  stay inside its deadline. A `thinking_disabled` call (the influencer filter)
  cannot turn thinking off on M3.1 and sends effort `low`.

`tests/test_model_registry.py` enforces Flash's `medium` default, `maxTokens = 32768`
cap and expanded `supportedReasoningEfforts` list.

Without `--apply`, `sync_models.py` only reports which owned sections differ.
The host system check warns when the registry-owned fields in live
`openclaw.json` drift, including the per-model overrides and global thinking
defaults.
`tests/test_model_registry.py` keeps model ids out of the cron contract and keeps
the client on the registry.

The `minimax-2` retry alias inherits `flash` defaults. The brief aliases
override only the keys listed under `models.flash.alias_params`.
Out of scope for the registry are history in docs and memory, the family matchers
(`/^MiniMax-M3(\b|[-.])/`) in OpenClaw/dsh patches; dsh's own default model and
non-MiniMax dsh catalogs; ports.
