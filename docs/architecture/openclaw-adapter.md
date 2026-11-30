# OpenClaw adapter and parity contract

OpenClaw is an external agent runtime, not an implementation detail to absorb
into clawock. It owns the model, conversation/session transcript, prompt
assembly, memory index, skill discovery, tool schemas and permissions, cron
scheduler, and delivery channel. clawock contributes a stable CLI plus portable
decision workflows, deterministic validation/reconciliation, artifacts and
receipts.

The adapter resolves a runtime at execution time instead of assuming this
server's filesystem. Installed packages may set:

- `CLAWOCK_OPENCLAW_BIN` — absolute OpenClaw CLI path;
- `CLAWOCK_OPENCLAW_HOME` — runtime state home (with `OPENCLAW_HOME` accepted as
  a compatibility fallback);
- `CLAWOCK_OPENCLAW_INSTALL_DIR` — npm/pnpm package root for operator checks.

Without overrides, the adapter resolves `openclaw` from `PATH`, uses
`~/.openclaw` as the external runtime state home, and discovers common npm/pnpm
package layouts on a best-effort basis. A service with a deliberately narrow
`PATH` should set an absolute `CLAWOCK_OPENCLAW_BIN`; an operator check that
inspects the installed JavaScript should set `CLAWOCK_OPENCLAW_INSTALL_DIR` when
its package manager layout cannot be discovered.

Cron SQLite, fossil history, workspace, session and memory-index paths are
derived from that selected home. These settings locate an external runtime;
they do not make clawock launch a model or own an agent loop.

## Context profiles

The contract was verified against the installed OpenClaw 2026.7.1 source and
its stored system-prompt reports. The machine-readable source is
`src/clawock/context/manifest.json`.

| Profile | Injected workspace files | History and lazy capabilities |
|---|---|---|
| interactive | `AGENTS`, `SOUL`, `TOOLS`, `IDENTITY`, `USER`, `HEARTBEAT`, `MEMORY` | existing session transcript; skill catalog; selected skill bodies; memory search |
| isolated cron | `AGENTS`, `SOUL`, `TOOLS`, `IDENTITY`, `USER` | isolated run transcript; skill catalog; selected skill bodies; memory tools remain runtime-owned |
| heartbeat full | same root context as interactive after bootstrap | configured heartbeat session; full runtime policy |
| heartbeat light | `HEARTBEAT` only | history depends on `isolatedSession`; runtime tools remain policy-controlled |
| bootstrap pending | normal roots plus `BOOTSTRAP` while setup is incomplete | primary interactive startup flow |
| subagent | `AGENTS`, `TOOLS` | subagent-owned context; other identity/memory files are not inherited as bootstrap |

The skills prompt is a catalog, not a concatenation of every `SKILL.md`. A
workflow payload that requires a strategy skill must still read that selected
body before analysis. The default memory-search source is `MEMORY.md` plus
`memory/*.md`; indexed session transcripts are a separate optional source.
Bare `/new` and `/reset` also receive OpenClaw-owned bounded startup context from
recent dated memory files. None of those surfaces may be replaced by copying a
five-file cron bundle into normal chat.

Audit the live workspace without invoking a model:

```bash
# every applicable profile, with completed lifecycle profiles reported separately
clawock context audit --workspace /path/to/workspace

# or one profile at a time
clawock context audit --workspace /path/to/workspace --profile interactive
```

## OpenClaw cron is a separate runtime contract

A passing context audit does not certify a scheduled workflow. Every OpenClaw
cron row also owns:

```text
schedule + timezone + DST + enabled state
                     │
payload.message ──► selected SKILL read + clawock preflight
                     │
             external model/tool loop
                     │
              clawock postflight
                     │
artifact generation + delivery receipt + watchdog state
```

The tracked payload templates in `config/cron-payloads/` are the reviewable
instruction source. A rule several jobs share has one text: a `_*.md` fragment
pulled in with `{{include:_name.md}}` and rendered into each live payload
(`_exec-contract.md`, the exec exit-code rule, is in all three strategy
payloads). A skill points at the payload rule instead of restating it. Live rows must preserve model/fallback/thinking/timeout,
full tool policy, `--no-deliver` versus postflight delivery ownership,
context/generation IDs, retry/idempotency, watchdog behavior and market-session
no-overlap windows. OpenClaw's managed memory-dreaming job is also runtime state;
it is inventoried separately because it is not a clawock market-workflow row.

Cutover order is deliberately conservative:

1. Snapshot prompt reports and live cron rows.
2. Prove interactive, cron and heartbeat profiles before moving root files.
3. Canary one low-risk scheduled run through the installed package adapter.
4. Compare context, artifact, delivery and watchdog receipts.
5. Roll through the remaining live rows only after parity holds.
6. Keep a named compatibility path until its final consumer and removal gate are
   documented.

System crontab and GitHub Actions are separate schedulers. They belong in the
end-to-end operations/freshness matrix and cannot be used as evidence that the
OpenClaw cron contract passed.
