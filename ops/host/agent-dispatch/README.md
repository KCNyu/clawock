# Agent dispatch

The host runner supervises Claude Code (`claude`), Codex (`codex`), OpenCode
(`opencode`), DeepSeek Harness (`dsh`), Google Antigravity CLI (`agy`) and
MiniMax Code (`mcode`). The [queue contract](../../../docs/architecture/task-queue.md)
covers task ordering, deadlines, mandates, appends, notification receipts and overrides.

> **Source of truth:** `/root/tools/agent-dispatch/` is an **installed copy**, not a
> standalone host-local repo. Edit `ops/host/agent-dispatch/` (runner/CLI/helpers/tests)
> and `ops/host/task_queue_ops.py` + `ops/host/model_prices.json` (queue ops & pricing)
> in a clawock worktree PR, merge after CI, then run `ops/host/refresh_live.sh` (or
> `install_agent_dispatch.sh` + `install_task_queue_ops.sh` with `--check`). Only
> `limits.env` and `notify.env` stay host-only.

## Model selection

Codex reads `$CODEX_HOME/models_cache.json` (normally `/root/.codex/models_cache.json`).
Only listed models participate. Versions compare by numeric components. The unit line
and task metadata use the resolved ID and effort. Changes are logged to stderr.

| Codex request | Result |
| --- | --- |
| No model | Latest available sol, medium effort by default |
| `--model sol`, `astra`, `luna` or `terra` | Latest in that family. Astra is the strongest and spends more of the five-hour quota. |
| Listed family ID, including one without a minor version | Latest in that family |
| `--model ID --model-exact` | Keep that listed ID. Append and answer preserve the original selection. |
| Other listed ID | Use unchanged |
| Unknown, hidden or missing family | Fail and list available IDs |

A missing, unreadable or stale catalog (no listed Astra with a minor release
beyond GPT-6 or a newer major) triggers a warning. Only an explicit full
`gpt-<version>-<family>` passes unverified. Refresh the Codex cache to restore discovery.

Claude uses the newest enabled version in the requested tier for numeric IDs
when a single fresh Claude Code account catalog is available. Otherwise the
configured choice stands. Use `--model` manually when discovery is unavailable.
MiniMax Code's `provider list --json` currently supplies no MiniMax model IDs.
The dsh headless profile lists configured routes only. Neither provides a reliable
available-version catalog here. Both retain their defaults and require manual
`--model` selection for changes.

Edit `ops/host/agent-dispatch/` in the repository. After merge, `refresh_live.sh`
runs `ops/host/install_agent_dispatch.sh` to back up changed files as
`.before-update` and install them under `/root/tools/agent-dispatch/`.
Verify with `ops/host/install_agent_dispatch.sh --check`.

`dispatch.sh` snapshots the installed `run-agent.sh` into `<task>/runner.sh` at
dispatch time and starts the unit on that read-only copy. The task keeps the same
runner bytes across quota waits, retries, continues and appends; updating or
editing the installed runner cannot corrupt an already-running task.

The runner adds a bounded wait contract to each launch. For future checks, return
a single fenced agent-dispatch later receipt with DONE. The runner releases
the slot and agent lock, keeps the session lock and requeues at the requested
time. A stall retry includes the quiet interval and any observed over-age tool.
For single-model agents, `MAX_CONSECUTIVE_STALLS` (default `2`, `0` disables)
stops repeated stall loops with `STOP_REASON=consecutive_stalls` and releases
the agent lock instead of holding it across the full attempt budget.

## MiniMax Code

Install `@minimax-ai/code` and configure its MiniMax Token Plan/API key first.
`dispatch.sh mcode` defaults to `minimax/MiniMax-M3.1-Flash` with `--effort low`;
use `--effort medium|high|xhigh|max` for harder work. The runner calls
`mcode exec --permission full --output-format json --prompt-mode coding` and
resumes with `--session`. mcode prints its `ExecResult` only at the end, so this
agent disables the stall detector and relies on the outer timeout; it also has
its own `MAX_RUNNING_MCODE` slot, queue, history, summary and model/effort
choices (`minimax/<model>`).

For `minimax/*` models, `quota.mjs mcode` reads the MiniMax Token Plan 5h and
weekly windows (same cached reader as the balance chip). On a 429/2056 quota
error, the runner schedules automatic wake-up only from a fresh exhausted plan
reading with a future reset time — never from a stale or failed reading.

Token accounting reads only the task's own `attempt<N>.json` `ExecResult` files
(requiring `usageIncomplete: false`, `usageTotalIncludesCacheRead: true`, and
`inputTokens + outputTokens + cacheReadTokens == totalTokens`), so resumed
sessions never double-count prior tasks and interrupted or incomplete attempts
stay unknown rather than undercounted. `read-result.py` extracts `output` when
`status == "succeeded"`. API-equivalent list-price estimates use
`ops/host/model_prices.json` (`MiniMax-M3.1-Flash`, `MiniMax-M4`,
`MiniMax-M4-Highspeed`) and are independent of the Token Plan subscription.

```bash
dispatch.sh mcode --name task-name --effort low --timeout 1800 < prompt.md
dispatch.sh mcode --name continuation --resume mvs_... < more.md
```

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
dispatch.sh append task-id < more.md            # default --queue (no interrupt); --now only for urgent corrections
dispatch.sh agy --name continuation --resume conversation-uuid < more.md
dispatch.sh prune-worktrees [--apply] [--bundle-dir DIR]   # audit/remove clean merged worktrees (dry-run default)
```

Model discovery is dynamic from `agy models` across three families (cached on disk with
a TTL shared by `dispatch.sh`, `run-agent.sh`, and `task_queue_ops.py`; failures are
short-cached and fail explicitly with a warning instead of silently falling back to an
older family):

- **`gemini-4`** (`gemini-4-neon-*`, `gemini-4-carbon-*`, `gemini-4-hydrogen-*`) — shares the `Gemini Models` quota group (`gemini-5h` + `gemini-weekly`).
- **`orchestrator`** (`gemini-pro-orchestrator-neon`, `gemini-pro-orchestrator`, `gemini-pro-orchestrator-argon`) — shares the `Gemini Models` quota group, takes no `--effort`.
- **`claude-5.5`** (`claude-opus-5-5-{low,medium,high}`, `claude-sonnet-5-5-{low,medium,high}`) — uses the independent `Claude and GPT models` (`3p`) quota group (`3p-5h` + `3p-weekly`).

Default effort selection (`--effort` without `--model`) stays Gemini-only and picks the
highest-priority available non-orchestrator Gemini family (`neon` → `carbon` → `hydrogen`;
when a family omits an effort such as Carbon without `xhigh`, that effort falls through
to the next family that provides it):

| Effort | Selection rule |
| --- | --- |
| low | Highest-priority available `*-low` (e.g. `gemini-4-neon-low`) |
| medium | Highest-priority available `*-medium` (e.g. `gemini-4-neon-medium`) |
| high (default) | Highest-priority available `*-high` (e.g. `gemini-4-neon-high`) |
| xhigh or max | Highest-priority available `*-xhigh` (e.g. `gemini-4-neon-xhigh`) |

Within a family and effort, automatic routing prefers the highest numeric version.
Work-type routing (`dispatch.sh agy --task-type <kind>`, or `agy-stream.py route <kind>`)
selects a family and applies per-group quota downgrade protection (5h remaining ≤ 25% or
weekly remaining ≤ 20%). `clawock-patrol` is explicitly rejected and stays on `opencode`:

| `--task-type` | Default model | Quota group | Tight-quota fallback / downgrade |
| --- | --- | --- | --- |
| `light` / `docs` / `check` | `Gemini Neon low` (or `medium`) | `gemini` | Stay on lowest Gemini tier |
| `code` / `issue` | `Gemini Neon high` | `gemini` | Switch to `Claude Sonnet high` if 3P ≥ 50%, else downgrade to `medium`/`low` |
| `review` / `arch` | `Claude Opus high` | `3p` | Switch to `gemini-pro-orchestrator-neon` if Gemini ≥ 50%, else downgrade to `Claude Sonnet medium` |

`--model` accepts any available model ID reported by `agy models` across all three
families. For models with an effort suffix (`gemini-4`, `claude-5.5`), an explicit
`--effort` must agree with the ID; `orchestrator` IDs reject `--effort`. Ordinary retries
stay within the same quota group (`gemini` rotates to default `medium`/`low`; `3p`
downgrades to `Claude Sonnet medium`/`low`). Use `--fallback-models` to supply an
explicit list of available `agy` model IDs.

Example `agy models` and `agy usage --json` lines:
```text
gemini-4-neon-medium           Gemini 4 Neon (Medium)
claude-sonnet-5-5-medium       Claude Sonnet 5.5 (Medium)
{"id":"gemini-5h",...} / {"id":"gemini-weekly",...} | {"id":"3p-5h",...} / {"id":"3p-weekly",...}
```

Gemini (`gemini-4`, `orchestrator`) and 3P (`claude-5.5`) have **independent** 5h and
weekly quota groups; 3P usage is never counted against Gemini limits. When a 3P bucket is
unused (`1970-01-01T00:00:00Z`), it is displayed as unconsumed (`未消耗`) rather than an
epoch timestamp. On confirmed exhaustion, `quota-reset --model <id>` wakes at
`max(reset)` of exhausted buckets in that model's own quota group. Confirmed exhaustion
follows the existing deadline and quota-resume budget, and the runner records when a
reset cannot be determined.

Print mode emits newline-delimited JSON. The runner learns `conversation_id`
from `init`, waits for the terminal `result`, and resumes with the saved
conversation and working directory. Files in each task directory include
`runner.sh`, `attempt<N>.jsonl`, `attempt<N>.err`, and `attempt<N>.agy.log`. The latter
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

### Recovery and cleanup

Save a private JSON dry run first. Ignored files, unknown host probes and
active handles block removal. Review ignored files independently. Never bulk
clean them. A merged squash tip must match the requested base and requires
`--bundle-dir` outside all candidate trees. Save the apply JSON as well.
Restore an ancestor with `git worktree add -b BRANCH PATH HEAD` using the
recorded commit. For a deleted squash branch, verify the bundle in the same
repository, fetch `refs/heads/BRANCH:refs/heads/BRANCH` from it, then run
`git worktree add PATH BRANCH`. Check for retained branches before restoring.

The runner formats terminal summaries in one place. Without Python it omits
the body and points to the local result. Intake still owns learning review.

## Batch settlement

Follow [the PR sequence](../../../CONTRIBUTING.md#dispatch-header) before
returning the worker report. Settlement happens before merge because waiting
for runner exit would deadlock tasks that also deploy. The host reads the
mandate and an exclusive plan under `~/.config/dispatch-issuer` plus live
PRs, ordered commits and Actions job receipts. A receipt hashes the PR number, run ID,
validate job ID, head and step conclusions. It attests CI results only.
Keep issue outcomes, free admission and review evidence separately.

The issuer uses OpenSSL 3 Ed25519. Provision `signing.pem` only in that
private host directory (0700 directory, 0600 file). Pin SHA-256 of the
DER public key via reviewed code. Keep the signing host, its administrators,
the installed helper, repository administration and workflow changes trusted.
Root workers on that host share this privilege. For mutually untrusted
workers isolate the issuer, mandate and plan store on a separate machine.
Never run candidate code with signing access. Rotate a compromised key by
replacing the pinned fingerprint through maintainer review and reissuing.

Only the issuer needs Actions variables write access. CI consumes a public
signed envelope via `vars` keyed by the task digest and rechecks PRs and Actions job receipts with the
job token. The 24-hour check runs on PR events. Revocation (delete the
variable) or expiration does not invalidate an already green check on
GitHub. Trigger a fresh body edit before merging after a delay or revocation.
Keep variables below GitHub's aggregate limit by revoking settled tasks.
Missing variables, API errors, closed unmerged parts and truncated lists
block validation. Retry after recovery. A prematurely opened PR needs a
new planned PR. Completed historical PRs require no backfill.
