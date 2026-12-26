# Host-Side Workbench Modules (Repository `ops/`)

The capabilities below live in the `KCNyu/clawock` Git repository (`ops/host/`, `ops/pages/`, `ops/growth/`) or the companion `clawock-dsh` npm package. They are **optional host-side operator infrastructure** — you do **not** need them to run the standalone `pip install clawock` CLI or `investment-decision` workflow.

## 1. Shared Markdown memory across coding agents (`ops/host/shared-memory/`)

One Markdown store shared by Claude Code, Codex, OpenCode, DeepSeek Harness, and Antigravity (ships the mechanism only, zero pre-populated personal notes):
- `scripts/memory.py`: read, search (BM25 + CJK segmentation), add/update/archive/forget, `doctor`, and scoped `inject --audience direct|worker|investment-cron`.
- `scripts/memctl`: separate Git history (`history.git`), hash-chained `ledger.jsonl`, credential redaction, `verify`, `doctor --deep` (checks real agent discovery across interactive and headless environments), `index-view`, and opt-in `retention` for private archives.
- `scripts/publish.py`: generates workspace `MEMORY.md` strictly from active `publish: public` topics (with `provenance.py` blocking any private-topic text leakage).
- `scripts/replay.py`, `scripts/retire.py`, `scripts/consolidate.py`, and `ops/host/promote_dreaming.py`: review-gated dreaming/consolidation pipeline with receipts and rollback.
- `openclaw/`: read-only OpenClaw memory corpus supplement plugin (`ops/host/install_memory_corpus_plugin.sh`).

## 2. Multi-agent task dispatch & patrol (`ops/host/agent-dispatch/`, `ops/host/patrol.sh`)

Queue and supervise independent systemd tasks across `claude`, `codex`, `opencode`, `dsh`, `agy`, and `mcode`:
- `dispatch.sh`: `--name`, `--effort`, `--model`, `--timeout`, `--key` (idempotency), `--context-file` (SHA-256 manifest, read-only material), `--resume`, `append`, `status`, `why`, `result`, `questions`, and `answer` (person-stage pause/resume under the same `mandate.json`).
- `mandate.json`: machine-readable permission boundary (e.g., `gateway.restart: allow|deny`, `live.refresh: allow|deny`).
- `ops/host/patrol.sh` & `ops/host/clawock-patrol/`: low-priority autonomous repository audit rounds with evidence filing gates (`gate_issue.py`, `triage.py`, `patrol_intel.py`).

## 3. DeepSeek Harness plugin (`clawock-dsh@0.5.2` on npm)

```bash
python -m pip install clawock
dsh plugin --profile web add clawock-dsh
mkdir -p ~/.dsh/skills
cp -r ~/.dsh/profiles/web/node_modules/clawock-dsh/skills/investment-decision ~/.dsh/skills/
```

Adds the **Decision Mind** trade-to-plan trace tab, the **Workbench** panel (provider quota windows, live task queue, patrol, 7-day token stats), and optional OpenClaw chat commands (`/dispatch-list`, `/dispatch-stats`).

## 4. Declarative desk profiles, cron/watchdogs, Pages & growth

- **Profiles**: `clawock profile examples/profiles/two-market/profile.json` selects markets, workflows, resources, and delivery targets declaratively.
- **Scheduled cron & watchdogs**: `config/cron-schedules.json` + `ops/host/sync_report_schedules.py` + `ops/host/check_crons.sh` + `clawock-{brief,report,intraday}-watchdog`.
- **Pages & SEO/growth**: `ops/pages/stage_site.py` builds the public static dashboard; `ops/growth/indexnow_submit.py`, `crawl_visibility.py`, and `repo_traffic.py` automate search indexing and traffic snapshots.
- **Skill registry host extension**: `ops/host/skillhub/` (`bash ops/host/install_skillhub_plugin.sh`).
