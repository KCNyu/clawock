# Agent dispatch

The host runner supervises Claude Code (`claude`), Codex (`codex`), OpenCode
(`opencode`), DeepSeek Harness (`dsh`) and Google Antigravity CLI (`agy`).
The [queue contract](../../../docs/architecture/task-queue.md) covers task
ordering, deadlines, mandates, appends, notification receipts and overrides.

## Antigravity

Install and sign in to the Antigravity CLI as the account that runs dispatch.
Run `agy models` and `agy usage --json` to check model availability and
authentication. The runner uses the existing CLI login. On v1.5.25 its OAuth
state and conversations are under `~/.gemini/antigravity-cli/`; the runner
never reads the token. The host's `limits.env` needs a `MAX_RUNNING_AGY` entry
and the display total `MAX_RUNNING` should include it.

```bash
dispatch.sh agy --name task-name --effort high --timeout 1800 --key task-key < prompt.md
dispatch.sh status task-id
dispatch.sh result task-id
dispatch.sh append task-id --queue < more.md
dispatch.sh agy --name continuation --resume conversation-uuid < more.md
```

Model discovery is dynamic from `agy models` (cached on disk with a TTL shared by
`dispatch.sh`, `run-agent.sh`, and `task_queue_ops.py`; failures are short-cached and
fail explicitly with a warning instead of silently falling back to an older family).

Default effort selection picks the highest-priority available non-orchestrator Gemini
family (`neon` → `carbon` → `hydrogen`; when a family omits an effort such as Carbon
without `xhigh`, that effort falls through to the next family that provides it):

| Effort | Selection rule |
| --- | --- |
| low (default) | Highest-priority available `*-low` (e.g. `gemini-4-neon-low`) |
| medium | Highest-priority available `*-medium` (e.g. `gemini-4-neon-medium`) |
| high | Highest-priority available `*-high` (e.g. `gemini-4-neon-high`) |
| xhigh or max | Highest-priority available `*-xhigh` (e.g. `gemini-4-neon-xhigh`) |

`--model` accepts any available Gemini model ID reported by `agy models`, including
orchestrator IDs (`gemini-pro-orchestrator*`), which take no `--effort`. For models
with an effort suffix, an explicit `--effort` must agree with the ID. Ordinary retries
can rotate to the default `medium` model (from `low`) or `low` (from other variants).
Use `--fallback-models` to supply an explicit list of available Gemini IDs.

Example `agy models` and `agy usage --json` lines:
```text
gemini-4-neon-medium           Gemini 4 Neon (Medium)
{"id":"gemini-5h","remaining_fraction":0.75,"reset_time":"..."} / {"id":"gemini-weekly","remaining_fraction":0.9,"reset_time":"..."}
```

All Gemini models share the `gemini-5h` and `gemini-weekly` quota buckets. Never
rotate models on confirmed exhaustion; `quota-reset` wakes at `max(reset)` of all
exhausted buckets so every depleted bucket has replenished. Confirmed exhaustion
follows the existing deadline and quota-resume budget, and the runner records when a
reset cannot be determined.

Print mode emits newline-delimited JSON. The runner learns `conversation_id`
from `init`, waits for the terminal `result`, and resumes with the saved
conversation and working directory. Files in each task directory include
`attempt<N>.jsonl`, `attempt<N>.err`, and `attempt<N>.agy.log`. The latter
is the CLI's diagnostic log. `result` returns the report and delivery metadata.
The provider reports no task-level USD cost. Token usage counts only completed
model steps in that task's attempts.

Antigravity discovers `AGENTS.md` and `.agents/skills` from the workspace.
Dispatch uses that discovery and the existing scoped memory recall.
In other working directories, read the shared-memory skill on demand when the
local project does not expose it. The CLI supports native hooks and MCP
configuration. Dispatch requires no hook, MCP server, or per-session settings
override. `--print` takes a prompt argument in v1.5.25. Supply large supporting
material with `--context-file`, which puts the material in the task directory.
