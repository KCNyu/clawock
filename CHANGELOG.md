# Changelog

What changed between the versions of the `clawock` distribution on PyPI.

Only the public package is released, so only changes a package consumer can
observe are listed here. The live KCNyu desk changes many times a day and its
record is the commit history, the dashboard and the evidence page — not this
file. Historical repository-only adapters appear below only where a release
step touched it.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
The newest heading here has to match the version in `pyproject.toml` — CI fails
otherwise, so a release cannot ship an entry that was never written.

## [0.5.3] — 2026-12-26

### Added

- Automated ClawHub public-skill sync job in `.github/workflows/release.yml` (`ops/publish/clawhub.py`) publishing all 11 reviewed public skills (`examples/openclaw-skills/*` and `examples/openclaw`) after each GitHub Release, preserving display names and moving tags. [#4510](https://github.com/KCNyu/clawock/pull/4510)
- Complete harness onboarding guides (`examples/claude-code/CLAUDE.md`, `examples/codex/AGENTS.md`, `examples/antigravity/AGENTS.md`, `examples/dsh/instruction.md`, `examples/openclaw/SKILL.md`), sanitized ClawHub skill suite, broker CSV importer, and external strategy plugin template. [#4504](https://github.com/KCNyu/clawock/pull/4504), [#4507](https://github.com/KCNyu/clawock/pull/4507)
- GIF smoothness gate (`validate_gif` frame/duration floors and `tests/test_dashboard_gif_smoothness.py`), visual-input hash guard for `screenshot-refresh.yml`, and CI cold-load CLS (`p50`/`p75 <= 0.1`) and font-weight assertions. [#4518](https://github.com/KCNyu/clawock/pull/4518), [#4521](https://github.com/KCNyu/clawock/pull/4521)

### Changed

- Public dashboard adopts continuous book-style canvas light without opaque grey surface blocks, converges typography weights to `{400, 500, 600, 700}`, standardizes `.topbar` on a single 1px bottom hairline (`--shadow-topbar` retired), and resolves README GIF reveal seam colors from the active light theme `--accent`. [#4506](https://github.com/KCNyu/clawock/pull/4506), [#4519](https://github.com/KCNyu/clawock/pull/4519), [#4521](https://github.com/KCNyu/clawock/pull/4521)
- Updated version references across the 11 public OpenClaw / ClawHub skills to `0.5.3`.

### Fixed

- Fixed YAML frontmatter parsing in `examples/openclaw-skills/clawock-agent-workbench/SKILL.md` (unquoted colon+space in `description`) so `clawock-agent-workbench` parses cleanly and all 10 skills under `examples/openclaw-skills/` are discoverable on ClawHub, and clarified public scorecard citations. [#4513](https://github.com/KCNyu/clawock/pull/4513)
- Eliminated mobile (`390px`) and desktop (`1440px`) cold-load layout shifts caused by pre-CSS body margin, mobile flex shrink-wrap on `.app main`, and pre-data height growth on `.hero-today` and `.status-capsule`. [#4521](https://github.com/KCNyu/clawock/pull/4521)
- Fixed Pages metadata/archive schema, broken research links, and weekly review synthesis/English recap publishing. [#4508](https://github.com/KCNyu/clawock/pull/4508), [#4515](https://github.com/KCNyu/clawock/pull/4515), [#4517](https://github.com/KCNyu/clawock/pull/4517)

## [0.5.2] — 2026-12-26

### Added

- Declarative four-layer Mode 6 report authoring architecture: `report_execution` slot/profile manifest in `config/cron-schedules.json` with `ops/host/sync_report_schedules.py` reconciler, typed `WriterCapabilities` / `ErrorClass` / `NormalizedUsage` contract in `clawock.reporting.writers.contract`, and declarative auditable same-model fallback policy engine in `clawock.reporting.policy` (`sanitize_brief_retry` → `standard_mode_retry` → fail-closed deterministic card on `1026`/`1027`/timeout). [#4315](https://github.com/KCNyu/clawock/pull/4315), [#4317](https://github.com/KCNyu/clawock/pull/4317), [#4318](https://github.com/KCNyu/clawock/pull/4318)
- Report presentation AST and golden linter (`clawock lint-reports`) covering scheduled market reports and pre-open briefs, plus unified daily action reconciliation across plans, chat cards, and the dashboard. [#4357](https://github.com/KCNyu/clawock/pull/4357), [#4425](https://github.com/KCNyu/clawock/pull/4425), [#4428](https://github.com/KCNyu/clawock/pull/4428)
- Strategy-lab daily attribution, gated forward research comparisons, and reviewed factor/news/RSI input release and rollback controls. [#4354](https://github.com/KCNyu/clawock/pull/4354), [#4355](https://github.com/KCNyu/clawock/pull/4355)
- Evergreen public guides for Claude Code / Codex / OpenClaw stock analysis (`/claude-code-stock-analysis.html`) and AI investment decision auditing (`/ai-decision-audit.html`), structured JSON-LD / GEO metadata, and Contributor Covenant `CODE_OF_CONDUCT.md`. [#4498](https://github.com/KCNyu/clawock/pull/4498), [#4499](https://github.com/KCNyu/clawock/pull/4499)

### Changed

- Updated `clawock` (PyPI) and `clawock-dsh` (npm) descriptions and package discovery keywords (`agent-skills`, `claude-code-skills`, `stock-analysis`, `financial-analysis`, `deepseek-harness`; removing inaccurate `mcp`). [#4499](https://github.com/KCNyu/clawock/pull/4499)
- `clawock-dsh` pins `@deepseek-ai/dsh-error` and `@deepseek-ai/dsh-typert-protocol` to `0.3.0-rc.4` and pairs Workbench error notices with actionable next steps. [#4330](https://github.com/KCNyu/clawock/pull/4330), [#4393](https://github.com/KCNyu/clawock/pull/4393), [#4397](https://github.com/KCNyu/clawock/pull/4397)
- All six Mode 6 market report slots (`hk-open`, `hk-mid`, `hk-pm`, `hk-close`, `us-open`, `us-close`) are cut over in `config/cron-schedules.json` from OpenClaw agent-turn sessions to the host `clawock report-run` runner (`mcode` writer + four-layer SOTA engine), with `ops/host/sync_us_cron_dst.py` reconciling seasonal US host-trigger crontab expressions from the same `clawock.scheduling.effective_schedule` truth. Rollback: revert the cutover commit on `master`, then run `ops/host/refresh_live.sh && python3 ops/host/sync_report_schedules.py --apply`.
- `clawock.reporting.brief` and `clawock.reporting.evidence` expose `{{plan_context.ack}}` for strict empty-plan reconciliation, rank high-signal filings/ratings/pricing ahead of generic notices while hoisting matched `research.*` records under movers, disambiguate cross-session `peer_scan` divergence anchors, and separate `{{anomalies.i.ticker}}` from time-window phrasing.
- `clawock.reporting.writers.openclaw` and `clawock.reporting.writers.mcode` share `normalize_single_shot_output`, isolate writer sessions, stay single-shot on revision, detect upstream error sentinels, and emit normalized usage telemetry; `clawock.automation.workflow_outcomes` reconciles host runner JSONL ledgers into `raw_execution`.
- Public dashboard views adopt a unified paper layout with shared site-menu, popover, and single-drawer controls, a compact Overview P&L strip, a Plan context bar, and mobile accessibility and narrow-width readability improvements. [#4383](https://github.com/KCNyu/clawock/pull/4383), [#4388](https://github.com/KCNyu/clawock/pull/4388), [#4396](https://github.com/KCNyu/clawock/pull/4396), [#4458](https://github.com/KCNyu/clawock/pull/4458), [#4461](https://github.com/KCNyu/clawock/pull/4461), [#4482](https://github.com/KCNyu/clawock/pull/4482), [#4484](https://github.com/KCNyu/clawock/pull/4484), [#4494](https://github.com/KCNyu/clawock/pull/4494)

### Fixed

- `clawock.harness.report` deduplicates shared-URL `live_information` news coverage across sibling tickers and catches garbled `近 <ticker>` phrasing; `clawock.harness.chat_card` normalizes markdown-prefixed `▎` section headers; `clawock.harness.validation` accepts explicit negated reduce refusals (`不设置任何减仓动作`, `不涉及减仓建议`).
- Unified publication metrics on `report_metrics.SCHEMA`, bound report and intraday actions/stances to current-generation records and per-line ledger receipts, suppressed structured claim echoes, and recovered malformed morning and intraday drafts before submission. [#4343](https://github.com/KCNyu/clawock/pull/4343), [#4344](https://github.com/KCNyu/clawock/pull/4344), [#4345](https://github.com/KCNyu/clawock/pull/4345), [#4350](https://github.com/KCNyu/clawock/pull/4350), [#4351](https://github.com/KCNyu/clawock/pull/4351), [#4421](https://github.com/KCNyu/clawock/pull/4421), [#4423](https://github.com/KCNyu/clawock/pull/4423), [#4441](https://github.com/KCNyu/clawock/pull/4441), [#4442](https://github.com/KCNyu/clawock/pull/4442), [#4443](https://github.com/KCNyu/clawock/pull/4443)
- Shared-memory maintenance pauses intake on provider rate limits, follows chained `superseded_by` links in private retention, rejects incomplete public structured layouts, and enables review-only 30-day zero-recall nomination in `retire.py`. [#4430](https://github.com/KCNyu/clawock/pull/4430), [#4488](https://github.com/KCNyu/clawock/pull/4488), [#4491](https://github.com/KCNyu/clawock/pull/4491), [#4493](https://github.com/KCNyu/clawock/pull/4493), [#4496](https://github.com/KCNyu/clawock/pull/4496)

## [0.5.1] — 2026-12-13

### Added

- `clawock report-run` unifies scheduled report execution across prepare, optional bounded agent research (`mcode`, `none`, `fake`), replaceable writers (`mcode`, `openclaw`, `fake`), semantic evidence binding (`{{id}}` placeholders), submit, and at most one repair turn. Adds `--authoring-mode narrative|strict` and `--research-file` on `clawock report-pipeline` and `clawock report postflight`, plus named `report-run` modes (`fast`, `deep`, `cheap`, `strict`). [#4276](https://github.com/KCNyu/clawock/pull/4276), [#4282](https://github.com/KCNyu/clawock/pull/4282), [#4291](https://github.com/KCNyu/clawock/pull/4291), [#4295](https://github.com/KCNyu/clawock/pull/4295), [#4296](https://github.com/KCNyu/clawock/pull/4296)
- Frozen market authoring replay (`python -m clawock.harness.authoring_replay`) replays saved report and intraday authoring fixtures through postflight validation and simulated delivery offline, or against same-generation recorded captures with `--record`. [#3973](https://github.com/KCNyu/clawock/pull/3973)
- Private section-level brief context usage tracing (`clawock.brief_usage`) records UTF-8 byte counts across model reads and fallback boundaries into owner-only daily logs (`CLAWOCK_BRIEF_TRACE=0` disables it). [#3921](https://github.com/KCNyu/clawock/pull/3921)
- `clawock-dsh` adds Antigravity (`agy`) Gemini quota windows and MiniMax Code (`mcode`) worker lane visibility in the Workbench and `/dispatch-list` / `/dispatch-stats` views. [#4095](https://github.com/KCNyu/clawock/pull/4095), [#4096](https://github.com/KCNyu/clawock/pull/4096), [#4273](https://github.com/KCNyu/clawock/pull/4273)

### Changed

- `clawock-dsh` targets DeepSeek Harness `0.3.0-rc.1` (`@deepseek-ai/dsh-typert-protocol ^0.3.0-rc.1`, `@deepseek-ai/dsh-error 0.3.0-rc.1`, peer `@deepseek-ai/cordis ~4.2.0`) and aligns the previously unpublished `0.6.0` repository manifest back onto the `0.5.1` release train. The Workbench adopts native DSH page grammar, adds patrol model-rotation visibility, refines `/dispatch-list` layout and shared panel UI projections, and removes the legacy `workbenchAction` Remote and inline NEEDS preset buttons (approvals stay in conversation). Restart DeepSeek Harness after upgrading `clawock-dsh` so host methods and the client bundle come from the same version. [#4270](https://github.com/KCNyu/clawock/pull/4270), [#4272](https://github.com/KCNyu/clawock/pull/4272), [#4300](https://github.com/KCNyu/clawock/pull/4300)
- Minimum `requests` floor raised to `>=2.33.0` (fixes CVE-2026-25645), and PyPI/npm package discovery keywords are expanded. [#3955](https://github.com/KCNyu/clawock/pull/3955), [#4301](https://github.com/KCNyu/clawock/pull/4301)
- Dashboard generations publish before report and intraday delivery on data-plane-only paths, isolating channel delivery timing from publication; dashboard views adopt an editorial multi-column layout bringing per-holding risk, signals, plan, and fill comparisons together with improved mobile readability and lighter rendering. [#4022](https://github.com/KCNyu/clawock/pull/4022), [#4264](https://github.com/KCNyu/clawock/pull/4264), [#4265](https://github.com/KCNyu/clawock/pull/4265), [#4268](https://github.com/KCNyu/clawock/pull/4268), [#4271](https://github.com/KCNyu/clawock/pull/4271), [#4294](https://github.com/KCNyu/clawock/pull/4294), [#4297](https://github.com/KCNyu/clawock/pull/4297)

### Fixed

- Portfolio accounting and settlement reject non-finite, unrepresentable, or invalid mark, cash, and bar inputs before deriving day P&L or committing reconciliations, roll back failed reconciliations cleanly, validate cached FX rates, fail closed on invalid canonical OHLC bars and malformed session dates, record unapplied split evidence, use per-market forward-adjusted endpoints across risk/regime/leverage, guard prior-session returns and HK opening-auction/vendor timestamps, and fix four Hypothesis-discovered numeric invariants. [#3914](https://github.com/KCNyu/clawock/pull/3914), [#3957](https://github.com/KCNyu/clawock/pull/3957), [#3963](https://github.com/KCNyu/clawock/pull/3963), [#3969](https://github.com/KCNyu/clawock/pull/3969), [#4046](https://github.com/KCNyu/clawock/pull/4046), [#4073](https://github.com/KCNyu/clawock/pull/4073), [#4130](https://github.com/KCNyu/clawock/pull/4130), [#4142](https://github.com/KCNyu/clawock/pull/4142), [#4180](https://github.com/KCNyu/clawock/pull/4180), [#4181](https://github.com/KCNyu/clawock/pull/4181), [#4192](https://github.com/KCNyu/clawock/pull/4192), [#4209](https://github.com/KCNyu/clawock/pull/4209), [#4212](https://github.com/KCNyu/clawock/pull/4212), [#4257](https://github.com/KCNyu/clawock/pull/4257), [#4262](https://github.com/KCNyu/clawock/pull/4262)
- CLI and harness commands resolve active workspace paths at invocation (`--workspace` / `CLAWOCK_WORKSPACE`), exclude synthetic FX from brief book totals, report invalid `clawock calendar` dates as usage errors, harden pipeline validation/repair guidance and prose checks, add gold backup sources and LLM 429 retries while distinguishing quota exhaustion from source outages, and improve brief/report/intraday recovery, WeChat slot-claim arbitration, and bounded preflight timeouts. [#3917](https://github.com/KCNyu/clawock/pull/3917), [#3918](https://github.com/KCNyu/clawock/pull/3918), [#3956](https://github.com/KCNyu/clawock/pull/3956), [#3978](https://github.com/KCNyu/clawock/pull/3978), [#4007](https://github.com/KCNyu/clawock/pull/4007), [#4045](https://github.com/KCNyu/clawock/pull/4045), [#4100](https://github.com/KCNyu/clawock/pull/4100), [#4106](https://github.com/KCNyu/clawock/pull/4106), [#4178](https://github.com/KCNyu/clawock/pull/4178), [#4182](https://github.com/KCNyu/clawock/pull/4182), [#4211](https://github.com/KCNyu/clawock/pull/4211), [#4216](https://github.com/KCNyu/clawock/pull/4216), [#4252](https://github.com/KCNyu/clawock/pull/4252), [#4298](https://github.com/KCNyu/clawock/pull/4298), [#4299](https://github.com/KCNyu/clawock/pull/4299)
- `clawock-dsh` distinguishes closed trace positions from missing P&L, surfaces unreadable decision ledgers on fill traces, preserves usable FX and discloses omitted trades, leaves unknown quota windows unfilled, separates no-run tasks from unpriced cost gaps, validates session dates and trace schemas, and bounds slow queue reads. [#3920](https://github.com/KCNyu/clawock/pull/3920), [#4027](https://github.com/KCNyu/clawock/pull/4027), [#4047](https://github.com/KCNyu/clawock/pull/4047), [#4077](https://github.com/KCNyu/clawock/pull/4077), [#4120](https://github.com/KCNyu/clawock/pull/4120), [#4186](https://github.com/KCNyu/clawock/pull/4186), [#4223](https://github.com/KCNyu/clawock/pull/4223), [#4258](https://github.com/KCNyu/clawock/pull/4258), [#4260](https://github.com/KCNyu/clawock/pull/4260)
- Dashboard cards preserve unknown numeric readings and gold projection horizons instead of fabricating zeroes, compute drawdown over full snapshot history, expose sidecar load failures, base holding stop distance on current quotes, fail closed on risk guardrails, and escape dynamic HTML. [#3916](https://github.com/KCNyu/clawock/pull/3916), [#4026](https://github.com/KCNyu/clawock/pull/4026), [#4048](https://github.com/KCNyu/clawock/pull/4048), [#4099](https://github.com/KCNyu/clawock/pull/4099), [#4184](https://github.com/KCNyu/clawock/pull/4184), [#4220](https://github.com/KCNyu/clawock/pull/4220), [#4222](https://github.com/KCNyu/clawock/pull/4222), [#4253](https://github.com/KCNyu/clawock/pull/4253), [#4254](https://github.com/KCNyu/clawock/pull/4254), [#4266](https://github.com/KCNyu/clawock/pull/4266)

## [0.5.0] — 2026-12-02

### Added

- `clawock report-pipeline` gives brief, market report, and intraday workflows a common prepare and submit interface. Prepare receipts identify the paths, evidence references, and constraints for the current generation. [#3842](https://github.com/KCNyu/clawock/pull/3842), [#3851](https://github.com/KCNyu/clawock/pull/3851)
- Brief, market report, and intraday validators resolve structured claims against the evidence captured for the same run. Invalid references can include valid replacement tokens from that generation. [#3759](https://github.com/KCNyu/clawock/pull/3759), [#3891](https://github.com/KCNyu/clawock/pull/3891)
- Published briefs retain a version chain so readers can inspect revisions after delivery. [#3474](https://github.com/KCNyu/clawock/pull/3474)

### Fixed

- The brief watchdog treats a completed scheduler turn with only preflight output as unfinished and can start recovery. Malformed delivery claims and report context fall through to the existing recovery paths. [#3891](https://github.com/KCNyu/clawock/pull/3891), [#3892](https://github.com/KCNyu/clawock/pull/3892)
- Concurrent updates preserve both writes to the same bar history. Decision matching retains fractional quantities, and cash reconciliation rejects movements with missing values before updating derived totals. [#3895](https://github.com/KCNyu/clawock/pull/3895)
- The DSH plugin shows unreadable portfolio inputs as unavailable in decision traces. A valid empty portfolio still reports zero fills. [#3894](https://github.com/KCNyu/clawock/pull/3894)
- Dashboard totals stay unavailable when market value is missing, and inline charts have accessible names. [#3896](https://github.com/KCNyu/clawock/pull/3896)

## [0.4.3] — 2026-11-13

### Added

- The DSH plugin's **Workbench** is a full page with Tasks, Providers and Overview segments, keeping the whole task detail, every provider quota window and the system overview on one surface, with a full-page queue on desktop and a drawer on phones ([#3273](https://github.com/KCNyu/clawock/pull/3273), [#3278](https://github.com/KCNyu/clawock/pull/3278), [#3280](https://github.com/KCNyu/clawock/pull/3280), [#3283](https://github.com/KCNyu/clawock/pull/3283)).
- Dispatch API 7: questions answered inside the task's own session, idempotency keys for automated callers, `dispatch.sh why`, waiting for external results without holding the agent lock, reaping tasks whose runner disappeared, and metadata search across earlier tasks ([#3249](https://github.com/KCNyu/clawock/pull/3249), [#3250](https://github.com/KCNyu/clawock/pull/3250), [#3251](https://github.com/KCNyu/clawock/pull/3251), [#3252](https://github.com/KCNyu/clawock/pull/3252), [#3253](https://github.com/KCNyu/clawock/pull/3253), [#3235](https://github.com/KCNyu/clawock/pull/3235)).
- Shared memory generates `MEMORY.md` from reviewed public topics, recalls from every session, reports consolidation and retirement candidates, and promotes reviewed dreaming candidates instead of editing live memory ([#3314](https://github.com/KCNyu/clawock/pull/3314), [#3315](https://github.com/KCNyu/clawock/pull/3315), [#3316](https://github.com/KCNyu/clawock/pull/3316), [#3320](https://github.com/KCNyu/clawock/pull/3320), [#3321](https://github.com/KCNyu/clawock/pull/3321)).
- Market cards add session progress and open risk follow-ups ([#3236](https://github.com/KCNyu/clawock/pull/3236)).
- The memory index is maintained offline, cutting KNN oversampling ([#3265](https://github.com/KCNyu/clawock/pull/3265)).

### Changed

- The sidebar has one Workbench entry; provider quotas, the task queue, and patrol/statistics/history live in its Providers, Tasks and Overview segments instead of a permanent footer row ([#3276](https://github.com/KCNyu/clawock/pull/3276), [#3278](https://github.com/KCNyu/clawock/pull/3278)).
- Provider rows print every quota window, colour by the tightest window, keep money in its local currency, and total mixed-provider API estimates in USD ([#3261](https://github.com/KCNyu/clawock/pull/3261), [#3303](https://github.com/KCNyu/clawock/pull/3303), [#3338](https://github.com/KCNyu/clawock/pull/3338), [#3340](https://github.com/KCNyu/clawock/pull/3340)).
- Agent dispatch runs OpenCode v2 and keeps external task prose in context files rather than the instruction ([#3254](https://github.com/KCNyu/clawock/pull/3254), [#3257](https://github.com/KCNyu/clawock/pull/3257)).
- Quota refresh and cancellation share one status path, and the dispatch price table follows the model registry ([#3238](https://github.com/KCNyu/clawock/pull/3238), [#3394](https://github.com/KCNyu/clawock/pull/3394)).

### Fixed

- A quote without a prior close clears its stale day change instead of publishing a made-up flat day, and a missing daily range stays distinct from an unknown session return ([#3245](https://github.com/KCNyu/clawock/pull/3245), [#3396](https://github.com/KCNyu/clawock/pull/3396), [#3438](https://github.com/KCNyu/clawock/pull/3438)).
- Ledger and bar readers keep quoted fills, interrupted archives and bar order from corrupting a later read ([#3428](https://github.com/KCNyu/clawock/pull/3428)); the durable FX ledger is keyed by HKT day and the published USDHKD is checked against it ([#3398](https://github.com/KCNyu/clawock/pull/3398), [#3434](https://github.com/KCNyu/clawock/pull/3434)).
- Brief generation folds its summary to the available headroom, reports an unreadable recovery state instead of going silent, re-reads a pending off-host fallback, re-stamps the read-budget warning, and commits only this generation's ledgers and snapshot ([#3388](https://github.com/KCNyu/clawock/pull/3388), [#3404](https://github.com/KCNyu/clawock/pull/3404), [#3405](https://github.com/KCNyu/clawock/pull/3405), [#3427](https://github.com/KCNyu/clawock/pull/3427), [#3432](https://github.com/KCNyu/clawock/pull/3432), [#3435](https://github.com/KCNyu/clawock/pull/3435)).
- Decision capital is weighted in USD, never by adding HKD and USD nominally ([#3426](https://github.com/KCNyu/clawock/pull/3426)).
- The dsh panel redacts credential parse errors, keeps task titles readable, contains modal focus and geometry, and no longer offers Stop on an ended task ([#3294](https://github.com/KCNyu/clawock/pull/3294), [#3330](https://github.com/KCNyu/clawock/pull/3330), [#3335](https://github.com/KCNyu/clawock/pull/3335), [#3336](https://github.com/KCNyu/clawock/pull/3336), [#3384](https://github.com/KCNyu/clawock/pull/3384)).
- Cron day-of-month and month expansion no longer fires quarterly jobs every day ([#3429](https://github.com/KCNyu/clawock/pull/3429)).
- Shared-memory audit, projection and recall checks fail closed instead of reporting green ([#3323](https://github.com/KCNyu/clawock/pull/3323), [#3324](https://github.com/KCNyu/clawock/pull/3324), [#3325](https://github.com/KCNyu/clawock/pull/3325), [#3326](https://github.com/KCNyu/clawock/pull/3326), [#3329](https://github.com/KCNyu/clawock/pull/3329)).
- Delivery failure receipts keep both the head and tail of the error, and macro, FX and quote labels name their session and source ([#3389](https://github.com/KCNyu/clawock/pull/3389), [#3393](https://github.com/KCNyu/clawock/pull/3393)).

## [0.4.2] — 2026-11-01

### Added

- HK discovery outside the book: licensed snapshots, dual-source coverage and gated drafts ([#3228](https://github.com/KCNyu/clawock/pull/3228), [#3230](https://github.com/KCNyu/clawock/pull/3230), [#3232](https://github.com/KCNyu/clawock/pull/3232)).
- Machine-readable dispatch mandate with attention-gated completion notices ([#3231](https://github.com/KCNyu/clawock/pull/3231)).
- Research inbox persisted to the workspace, with valuation provenance on the exposed records ([#3218](https://github.com/KCNyu/clawock/pull/3218)).
- Delivered cron cards name the model and the run cost ([#3226](https://github.com/KCNyu/clawock/pull/3226)).
- Reply footer reports session cost and the exact cache-hit percentage ([#3224](https://github.com/KCNyu/clawock/pull/3224), [#3229](https://github.com/KCNyu/clawock/pull/3229)).
- Every configured model carries its official list price, including DeepSeek V4.1 Flash peak and off-peak rates and MiniMax-M3.1-Flash ([#3223](https://github.com/KCNyu/clawock/pull/3223), [#3225](https://github.com/KCNyu/clawock/pull/3225), [#3227](https://github.com/KCNyu/clawock/pull/3227)).

### Changed

- The chat chain asks DeepSeek first and falls back to MiniMax ([#3220](https://github.com/KCNyu/clawock/pull/3220)).
- Today's P&L moves into the chat card summary table, and every card gives one answer per holding ([#3194](https://github.com/KCNyu/clawock/pull/3194), [#3195](https://github.com/KCNyu/clawock/pull/3195)).
- The Risk exposure card is rebuilt per currency leg and the side stripes are retired ([#3185](https://github.com/KCNyu/clawock/pull/3185)).

### Fixed

- Risk guardrails carry missing book values consistently, and console help no longer exceeds its own guardrail ([#3215](https://github.com/KCNyu/clawock/pull/3215), [#3222](https://github.com/KCNyu/clawock/pull/3222)).
- Dashboard holdings keep missing daily ranges, and the duplicate overflow selector is gone ([#3211](https://github.com/KCNyu/clawock/pull/3211), [#3213](https://github.com/KCNyu/clawock/pull/3213)).
- News-heavy days trim tail events instead of stopping the brief, pre-open fallback scans skip completed work, and a failed FX fetch reads the cached rate ([#3184](https://github.com/KCNyu/clawock/pull/3184), [#3199](https://github.com/KCNyu/clawock/pull/3199), [#3209](https://github.com/KCNyu/clawock/pull/3209)).
- Cron health counts report commits that carry a validation suffix, and the intraday watchdog rebuilds the slot context when every attempt failed before preflight ([#3197](https://github.com/KCNyu/clawock/pull/3197), [#3198](https://github.com/KCNyu/clawock/pull/3198)).
- Dreaming candidates are reviewed before permanent promotion ([#3193](https://github.com/KCNyu/clawock/pull/3193)).
- Pillow floor raised to 13.0.0, the first release without open advisories ([#3182](https://github.com/KCNyu/clawock/pull/3182)).

## [0.4.1] — 2026-10-23

### Added

- Intraday research plugins `intraday_breakout`, `intraday_reversion` and `intraday_vwap`, with `strategy-lab` replay/study workflows, account-aware net costs, walk-forward evidence and explicit research-only permissions ([#3062](https://github.com/KCNyu/clawock/pull/3062)).
- Intraday research evidence cards and traceable manual order recommendations, including expiry, historical net results and costs, stop-buyback semantics and audit fingerprints; recommendations do not place orders ([#3070](https://github.com/KCNyu/clawock/pull/3070), [#3077](https://github.com/KCNyu/clawock/pull/3077), [#3080](https://github.com/KCNyu/clawock/pull/3080), [#3104](https://github.com/KCNyu/clawock/pull/3104)).
- Headless dsh task dispatch, a dedicated queue slot, per-run estimated costs, `/dispatch-stats`, task-chip statistics and patrol views in `clawock-dsh` ([#3040](https://github.com/KCNyu/clawock/pull/3040), [#3042](https://github.com/KCNyu/clawock/pull/3042), [#3045](https://github.com/KCNyu/clawock/pull/3045), [#3060](https://github.com/KCNyu/clawock/pull/3060), [#3061](https://github.com/KCNyu/clawock/pull/3061)).
- DeepSeek Search alongside Tavily for news retrieval ([#3046](https://github.com/KCNyu/clawock/pull/3046)).
- Shared-memory host toolkit and read-only OpenClaw corpus plugin, `memctl doctor` duplicate-memory diagnostics, and Chinese search with rarity-weighted words and partial-match credit ([#3065](https://github.com/KCNyu/clawock/pull/3065), [#3066](https://github.com/KCNyu/clawock/pull/3066), [#3067](https://github.com/KCNyu/clawock/pull/3067), [#3068](https://github.com/KCNyu/clawock/pull/3068), [#3079](https://github.com/KCNyu/clawock/pull/3079), [#3081](https://github.com/KCNyu/clawock/pull/3081)).
- `dispatch.sh adopt` for handing Claude sessions to quota-aware runner continuation, plus automatic free-model catalog audits and patrol model selection ([#3096](https://github.com/KCNyu/clawock/pull/3096), [#2995](https://github.com/KCNyu/clawock/pull/2995), [#2996](https://github.com/KCNyu/clawock/pull/2996)).

### Changed

- Chat cards render from structured slot data, with bold heading/today lines and tabular totals; brief packet summaries fold to fit their budget ([#3092](https://github.com/KCNyu/clawock/pull/3092), [#3103](https://github.com/KCNyu/clawock/pull/3103), [#3113](https://github.com/KCNyu/clawock/pull/3113), [#3163](https://github.com/KCNyu/clawock/pull/3163)).
- `config/models.toml` owns model IDs, parameters and fallback chains. MiniMax uses the GA `MiniMax-M3.1-Flash` ID and documented `adaptive` thinking ([#3091](https://github.com/KCNyu/clawock/pull/3091), [#3087](https://github.com/KCNyu/clawock/pull/3087), [#3097](https://github.com/KCNyu/clawock/pull/3097)).
- Briefs, analyzers and dashboard views distinguish session price returns from position P&L, use the same input ledger for accounting checks, and render risk against the configured policy caps ([#3035](https://github.com/KCNyu/clawock/pull/3035), [#3036](https://github.com/KCNyu/clawock/pull/3036), [#3104](https://github.com/KCNyu/clawock/pull/3104), [#2987](https://github.com/KCNyu/clawock/pull/2987), [#2992](https://github.com/KCNyu/clawock/pull/2992)).

### Fixed

- Quote integrity preserves HK dual-source divergence and exposes a warning, handles missing previous closes without fabricating flat returns, clears intraday ranges across sessions, and accepts floating-point rounding at existing tolerances ([#3104](https://github.com/KCNyu/clawock/pull/3104), [#3155](https://github.com/KCNyu/clawock/pull/3155), [#3161](https://github.com/KCNyu/clawock/pull/3161)).
- Decision coverage separates never-triggered episodes from unresolved ones; flat outcomes remain in win-rate denominators, reconstructed opening lots do not become real fills/T+1 verdicts, and legacy mind rows do not inflate pending plan counts ([#3122](https://github.com/KCNyu/clawock/pull/3122), [#3145](https://github.com/KCNyu/clawock/pull/3145), [#3155](https://github.com/KCNyu/clawock/pull/3155), [#3161](https://github.com/KCNyu/clawock/pull/3161)).
- Trim projections jointly recalculate the remaining position and leg denominator, attribute concentration claims to the correct holding, and show current-book scenarios beside frozen plan rationales with explicit price bases ([#3138](https://github.com/KCNyu/clawock/pull/3138), [#3147](https://github.com/KCNyu/clawock/pull/3147), [#3155](https://github.com/KCNyu/clawock/pull/3155), [#3156](https://github.com/KCNyu/clawock/pull/3156), [#3162](https://github.com/KCNyu/clawock/pull/3162)).
- Public scorecards verify the published ledger's fingerprint and ancestry; stop, peer-divergence and leveraged-sibling checks use session returns rather than new-lot P&L ([#3129](https://github.com/KCNyu/clawock/pull/3129), [#3145](https://github.com/KCNyu/clawock/pull/3145)).
- Brief revisions remain visible after delivery through either channel; collector crashes survive diagnostic retries, fallback-only delivery is marked degraded, and watchdog waiting and bar freshness follow their actual writers and schedules. Rate-limited reports can receive a deterministic Telegram backstop ([#3106](https://github.com/KCNyu/clawock/pull/3106), [#3130](https://github.com/KCNyu/clawock/pull/3130), [#3149](https://github.com/KCNyu/clawock/pull/3149), [#3162](https://github.com/KCNyu/clawock/pull/3162)).
- Empty delivery windows no longer reuse an earlier card silently, stale queue/provider readings show their last successful timestamp, and intraday banners expire with their session ([#3084](https://github.com/KCNyu/clawock/pull/3084), [#3122](https://github.com/KCNyu/clawock/pull/3122), [#3146](https://github.com/KCNyu/clawock/pull/3146), [#3013](https://github.com/KCNyu/clawock/pull/3013)).
- Dispatch inbox closure is atomic, terminal and continuation evidence is retained, and exhausted retries report rate limits; workflow errors retain stage distinctions, while missing shadow counts remain unknown instead of becoming zero ([#3014](https://github.com/KCNyu/clawock/pull/3014), [#3015](https://github.com/KCNyu/clawock/pull/3015), [#3017](https://github.com/KCNyu/clawock/pull/3017), [#3019](https://github.com/KCNyu/clawock/pull/3019), [#3039](https://github.com/KCNyu/clawock/pull/3039), [#3112](https://github.com/KCNyu/clawock/pull/3112)).
- Additional evidence and rendering corrections preserve zero-price triggers and HK cards with missing underlying moves, report source failures instead of empty evidence, classify Eastmoney forums correctly, and use full DCA history for gold counterfactuals ([#3104](https://github.com/KCNyu/clawock/pull/3104), [#3108](https://github.com/KCNyu/clawock/pull/3108), [#3047](https://github.com/KCNyu/clawock/pull/3047), [#3003](https://github.com/KCNyu/clawock/pull/3003)).

## [0.4.0] — 2026-10-14

Strategies and signal sources become plugins. The computations the brief,
report and intraday paths run are now mounted from declared rows, a research
composition can search a strategy's parameters without ever gaining live
permission, and each signal source states its units, windows and missing-data
policy. A row is an import path, so a plugin can come from any installed
package. **Restart DeepSeek Harness after upgrading `clawock-dsh`** so its
host methods and client bundle come from the same version.

### Added

- **Plugin host for strategies and signal sources** (`clawock.plugin_host`).
  The `live` list in `<workspace>/config/strategy-plugins.json` composes
  thirteen rows — factors, daily bars, the add/left-side/pre-position and
  intraday policies, bar estimators, the signal panel, sentiment, morning
  scans and strategy scores. Without the file, or without a `live` key, the
  shipped rows run; a malformed `live` list is an error rather than a silent
  fallback. A row that fails to import or configure fails alone: reading its
  service names the row and the error, and other services keep working
  (#2897, #2907, #2913, #2919, #2925).
- **Declared signal sources.** A row marked `"signal_source": true` mounts
  only with a valid `SIGNAL_SOURCE`: inputs, every output's unit, window and
  missing value, and a missing-data policy that may never serve a stale value.
  Eight sources ship (#2919, #2923).
- **`clawock strategy-lab`** — `list`, `sources`, `optimize`, `record`,
  `ledger`, `evolution`, `row-edits` and `verify` over the research
  composition declared in the same file's `plugins` list (without the file,
  the commands that mount plugins exit as not set up). The walk-forward
  optimiser reads forward-adjusted bars (or the raw store), scores the declared grid by
  out-of-sample rank IC, reports cost-adjusted excess return and coverage
  sensitivity, and judges each proposal by the registered gate and optional
  alternate gates. Every verdict is kept in a ledger; a cleared candidate is
  registered and scored on later sessions; a row edit may be proposed after
  60 prospective sessions. Proposals, registrations and row edits always
  carry `live_permission: false`, and nothing applies a row edit (#2897,
  #2902, #2904, #2914, #2919, #2923).
- **The brief context carries `strategy_scores`**: each lab strategy's score
  and rank under its registered parameters, with null and a reason for
  missing or stale names. No action or size is computed from it (#2923).
- **Research and evaluation commands:** `clawock discover-stocks`
  (holding-independent US candidates from a free snapshot, no trade
  authority), `clawock evaluate-methods` (method payoff and probability
  reports, frozen prospective shadow trials) and `clawock decision-audit`
  (#2769, #2853, #2874).
- **Model tools `compute` and `observations`**: restricted expressions with
  replayable receipts that the numeric checks accept, and the dated rows a
  verdict was built from (#2847).

### Changed

- **Risk caps are review state, not breaches.** Single-name, leveraged
  single-name, correlated-cluster and leveraged-ETF sleeve caps default to
  100% of a leg, a name above 35% becomes a concentration review row, the US
  beta cap is 6.0 and add room is cash. The leveraged-ETF hard stop and the
  regime de-lever remain enforced, and the HK regime multiplier still scales
  the leveraged sleeve. Holdings on a strategy with `forbid_reduce_advice`
  get neither reduction (#2846, #2873).
- **Plan review has three channels.** Facts and feasibility can refuse a
  plan; disagreement with the registered strategy is recorded as an objection
  instead (#2850).
- **Live daily factors use forward-adjusted bars** (`adjustment: qfq` on the
  `daily-bars` row; `raw` restores the previous requests) (#2912).
- **Report and intraday cards print open plan orders themselves**, and the
  intraday card names what changed (#2808, #2845).
- **Package metadata:** new PyPI and npm descriptions, and the Evidence link
  points to the dashboard's Reflect tab (#2959, #2978).
- **The public dashboard follows a written design system** with an
  interactive first-screen curve and glass cards; phone layouts no longer
  scroll sideways (#2888, #2891, #2895, #2900, #2906). The site is in the
  repository, not the wheel.
- **`clawock-dsh`: provider quotas refresh only while their numbers are on
  screen**, the last good reading survives a restart, and an exhausted quota
  is no longer worded as a lost login (#2882, #2892).

### Fixed

- **Brief off-host fallback writes the same plan and judgment as the host
  brief**, with up to two bounded repair turns when a reply is rejected
  (#2823, #2824, #2825, #2826).
- **Integrity checks expose bar-store outages** and fail closed on
  uncovered books; rows without a quote are valued at their carried value
  in leg totals (#2890, #2972, #2975).
- **Drawdown readouts settle the deepest and the in-progress episode
  separately**, so a gap to the high cannot read as recovered (#2881, #2884).
- **Public JSON payloads are scanned for credentials** before publication
  (#2945).
- **Losses print with one minus sign** across rates, bare numbers, chart axes
  and the `clawock-dsh` balance chip (#2966).
- **Preflight and delivery records keep their outcomes**: a crashed collector
  is recorded, and a slot's outcome belongs to the attempt that delivered it
  (#2970, #2971, #2974).

## [0.3.1] — 2026-10-07

A maintenance release for the Python package and `clawock-dsh`, with corrected
session accounting, clearer evidence and delivery readouts, and task-panel
improvements. **Restart DeepSeek Harness after upgrading `clawock-dsh`** so its
host methods and client bundle come from the same version.

### Added

- **`clawock-dsh`: `/dispatch-list` for OpenClaw**, sharing the sidebar's
  provider balances, task queue, recent completions and patrol view (#2168).
- **`clawock-dsh`: task timelines, append history and patrol coverage**, with
  readable findings, links to full task logs and Markdown chat layouts
  (#2425, #2426, #2443, #2518, #2529).

### Changed

- **Dependency updates:** Python now requires `requests>=2.32.4` to include
  the credential-leak fix; the DSH protocol, client store and UI slots move
  to the `0.2.0-rc.2` line (#2165, #2578).
- **The README and its diagrams explain the complete workflow before setup**,
  with separate US/HK return curves, evidence and judgment feedback loops,
  and consistent icons and flow types (#2664, #2735, #2736, #2740, #2749).

### Fixed

- **Portfolio accounting follows each market's trading session.** Per-lot
  daily P&L handles same-session buys; malformed ledger rows are reported;
  unknown sessions fail the integrity check without crashing; quote refreshes
  preserve concurrent ledger edits and previous closes (#2355, #2400, #2408,
  #2505, #2650). Leveraged bars are checked against their underlying where
  evidence is available, and suspect settlement marks carry refusal reasons
  (#2357, #2601).
- **Lifecycle CLI flags match the selected phase and report mode**, optional
  dependency errors name the required extra, and brief fallback honors the
  selected workspace (#2554, #2619, #2651, #2734).
- **Brief and intraday evidence checks use complete, dated sources.** News
  windows follow publication time, stale-news checks cover all reference
  families, trigger text and currency totals are grounded in source data,
  and scorecard provenance detects rewritten rows (#2236, #2257, #2357,
  #2475, #2584, #2598).
- **Delivery and health checks preserve failures and recovery evidence.**
  Watchdogs wait for an in-flight attempt, WeChat backstops deduplicate across
  checkouts, due slots with no record are counted, and rollups retain actual
  delivery timestamps and degradation reasons (#2237, #2314, #2483, #2487,
  #2602, #2648, #2649, #2718).
- **Dashboard tabs and financial readouts are reliable on first use.**
  Inactive panels are inert; tab switching no longer waits on a failed load;
  negative amounts keep their sign; return windows, exposure bases, sample
  counts, source dates and holding sessions are labelled consistently
  (#2511, #2513, #2555, #2581, #2582, #2583, #2600, #2611, #2697, #2719).
- **`clawock-dsh` reports unreadable balances and queues as unavailable**,
  expires trace caches, and re-renders changed FX provenance instead of
  retaining stale labels (#2184, #2319, #2360, #2586, #2659, #2696).
- **Published Markdown rejects unsafe link targets and escapes model HTML**;
  public workflow records redact host paths (#2192, #2235, #2314, #2356).
- **Release npm verification tolerates registry propagation** and compares
  the served package with a fresh build in a separate readback job, allowing
  the GitHub Release after both registries accept publication (#2156, #2319).

## [0.3.0] — 2026-09-29

A minor bump: a new public command, new intraday harness surfaces and a new
DSH plugin panel. Nothing was removed and no dependency changed. The DSH plugin
ships on the same version. **Restart DeepSeek Harness after upgrading
`clawock-dsh`**: the panel adds host methods, and the host half of a plugin
loads only at start, so a new client stays paired with the old host until then.

### Added

- **`clawock live-sources` ([#1935]).** Free live news and disclosures
  (HKEXnews, EDGAR full-text search, Google News, Yahoo RSS, 同花顺 and 东财
  7×24) for any harness. It is budgeted and timed, and each item is labelled
  with its publication time.
- **Intraday harness: a core packet plus an addressable reference layer
  ([#1882]).** `intraday preflight --judgment-packet` prints only the
  judgment-relevant fields; the rest is fetched on demand with
  `clawock tool intraday_reference`. There is also an information lane with
  timestamped items ([#1885]) and one web search per mover per session
  ([#1887]).
- **Add-side reads ([#1872], [#1888], [#1953]).** The brief and the intraday
  card share one implementation. Evidence is graded, pullback candidates are
  allowed, and discipline downgrades a read. Left-side scale-in runs in
  observe mode: its rows carry no size ([#2040]).
- **`clawock-dsh`: one provider panel ([#2037]).** Claude and Codex quota
  windows, the DeepSeek and MiniMax balances and the OpenCode free pool sit in
  one sidebar cell. On a host that runs clawock's agent-dispatch, the panel
  also shows the task queue, which can be steered from the chip ([#1951]).
  Each row opens a detail layer ([#1775], [#2136]), and every row shares one
  grid with role-coloured status chips ([#2129]).
- **`clawock-dsh`: localized client ([#1660])**, with `LICENSE` and
  `SECURITY.md` shipped in the package ([#1524]).

### Changed

- **`clawock-dsh`: the balance lives in the sidebar foot and opens as a
  popover ([#1529], [#1533])**, instead of replacing the main column.
- **Every intraday slot sends a card ([#1865]).** A slot with no change says
  so in one line, rather than staying silent.
- **The README (the PyPI project page) was rebuilt around what a first-time
  reader needs ([#2150]).** It adds a two-line install at the top, a linked
  logo wall of the supported harnesses, real OpenClaw and DSH captures, and a
  plugin section.

### Fixed

- **The Finnhub key is sent as a header ([#1845])**, so a provider error
  message can no longer echo it into a published artifact.
- **Model prose is escaped in the published brief ([#2111]).**
- **HK quote timestamps are parsed for the staleness gate ([#2117]).**
- **Writes to the decision ledger can be read back by a strict parser
  ([#1739])**, and portfolio reconciliation is serialized against quote
  writes ([#1812]).
- **`clawock-dsh` loads on hosts that ship React 18 ([#1655]).** It also keeps
  malformed share counts out of the traces wire ([#1824]), and state chips in
  the sidebar are no longer clipped ([#2138]).

[#1524]: https://github.com/KCNyu/clawock/pull/1524
[#1529]: https://github.com/KCNyu/clawock/pull/1529
[#1533]: https://github.com/KCNyu/clawock/pull/1533
[#1655]: https://github.com/KCNyu/clawock/pull/1655
[#1660]: https://github.com/KCNyu/clawock/pull/1660
[#1739]: https://github.com/KCNyu/clawock/pull/1739
[#1775]: https://github.com/KCNyu/clawock/pull/1775
[#1812]: https://github.com/KCNyu/clawock/pull/1812
[#1824]: https://github.com/KCNyu/clawock/pull/1824
[#1845]: https://github.com/KCNyu/clawock/pull/1845
[#1865]: https://github.com/KCNyu/clawock/pull/1865
[#1872]: https://github.com/KCNyu/clawock/pull/1872
[#1882]: https://github.com/KCNyu/clawock/pull/1882
[#1885]: https://github.com/KCNyu/clawock/pull/1885
[#1887]: https://github.com/KCNyu/clawock/pull/1887
[#1888]: https://github.com/KCNyu/clawock/pull/1888
[#1935]: https://github.com/KCNyu/clawock/pull/1935
[#1951]: https://github.com/KCNyu/clawock/pull/1951
[#1953]: https://github.com/KCNyu/clawock/pull/1953
[#2037]: https://github.com/KCNyu/clawock/pull/2037
[#2040]: https://github.com/KCNyu/clawock/pull/2040
[#2111]: https://github.com/KCNyu/clawock/pull/2111
[#2117]: https://github.com/KCNyu/clawock/pull/2117
[#2129]: https://github.com/KCNyu/clawock/pull/2129
[#2136]: https://github.com/KCNyu/clawock/pull/2136
[#2138]: https://github.com/KCNyu/clawock/pull/2138
[#2150]: https://github.com/KCNyu/clawock/pull/2150

## [0.2.0] — 2026-09-14

A minor bump rather than 0.1.10: `numpy` and `scipy` became required
dependencies and the `compute` extra is gone. The DSH plugin ships on the same
version.

### Changed

- **`numpy` and `scipy` are required ([#1202]).** `portfolio/risk.py`, the
  module behind the packaged `portfolio-risk` command, imported numpy at the top
  level while numpy sat in an optional extra, so on a clean install that command
  failed on its first line. scipy joins it for the covariance, allocation and
  stress work that landed in the same change.
- **The empty `compute` extra is removed; `clawock[market]` installs the
  `yfinance` quote fallback ([#1321], [#1325]).** yfinance is the last hop of
  the HK quote chain and the fifth of seven US providers. It was declared
  nowhere, so an install that followed the metadata silently lost that hop.
- **The pre-open brief is rendered by the harness, not written by the model
  ([#1232], [#1234]).** The model supplies the judgment (schema v3) and
  `clawock.harness.brief_render` produces the report and the WeChat card;
  `clawock brief render` runs that step on its own, with `--dry-run` and
  `--date`.
- **Report and intraday postflights accept only the prose form ([#1279]).** The
  legacy input, where the model handed back a whole report including its own
  copy of the data block, is removed together with
  `validation.check_raw_tables_verbatim`.
- **Run cards use schema 2 ([#1203]).** Reproduction keys now cover registered
  seeds, library versions and configuration contents; old keys no longer match
  reruns. `clawock run-card --diff` and `--verify` explain changes and check the
  recorded environment, with a separate digest for the resulting metrics.
- **Module workspace defaults no longer follow the process's current directory
  ([#1254]).** They resolve from the package tree; `CLAWOCK_WORKSPACE` still
  overrides that default for an external book.
- **The packaged automation LLM client uses MiniMax only ([#1488]).** The
  OpenCode fallback and its `fallback_*` arguments are removed. Influence-feed
  filtering failures retain only fresh, previously scored entries instead of
  publishing unscored candidates.
- **Automation validates model output before publishing ([#1267]).** Empty,
  stub-length or incomplete reports are refused; structured influence-feed
  scores are checked before use.
- **Delivered postflights with advisory warnings exit 0; failed products exit
  2 ([#1433]).** Report, intraday and brief now share this exit-code contract.

### Added

- **`clawock calendar <market> --status` ([#1429])** prints `OPEN` / `CLOSED`
  and always exits 0, for callers that read the output rather than the exit
  code. The bare command still exits 1 on a closed session.
- **Covariance, allocation and stress modules for portfolio risk ([#1162],
  [#1165], [#1186]).**
- **`clawock signal-panel` evaluates registered signals on the cross-section
  ([#1131], [#1199], [#1201], [#1236]).** It reports rank IC, quantile returns,
  turnover and persistence, fixed-horizon and triple-barrier outcomes, placebo
  tests and leave-one-ticker-out checks.
- **Evaluation modules for selection uncertainty, drift and attribution
  ([#1128], [#1197], [#1204], [#1205]).** These add purged CSCV/PBO, block
  bootstrap intervals, deflated Sharpe, distribution-drift diagnostics, factor
  attribution and a combined evaluation grade.
- **`clawock validate-regime-hmm` and `clawock evaluate-add-shapes`
  ([#1208], [#1341])** compare probabilistic regimes and entry shapes against
  baselines. They measure alternatives without changing live decision rules.
- **Daily-bar liquidity and volatility estimators ([#1200])** include spread
  and illiquidity estimates, EWMA and GARCH volatility, with explicit missing
  values when the data cannot support an estimate.
- **Scorecard provenance and net shadow returns ([#1127], [#1218]).**
  `clawock scorecard-provenance --check --recompute` traces metrics to ledger
  rows. Shadow results retain the gross curve and add a net curve under stated
  commission and spread assumptions.
- **Optional decision debate and magnitude forecasts ([#1129], [#1239]).**
  Decisions can retain their supporting/opposing cases and `expected_move_pct`;
  coverage and forecast-magnitude errors are reported separately.
- **Decision-packet section queries accept `thesis`, `execution`, `history`,
  `information` and `status` ([#1374])** as well as the original seven sections.
- **`clawock decision-map` ([#1206])** joins decisions to the signal snapshots
  available when they were made, with explicit payload-size degradation.
- **`clawock cron-trigger --job-name ...` ([#1443], [#1498])** queues an
  OpenClaw job from a host scheduler after checking ownership and current job
  state; `--check` validates without triggering a run.
- **`clawock-dsh` shows Codex quota ([#1480]).** Codex is a fourth balance
  provider, read through the official `codex app-server` rate-limit call, with
  the 5-hour and weekly windows. Codex OAuth tokens are never read or
  forwarded. A quota warning now names the window that crossed the line
  ([#1486]).

### Fixed

- **`clawock-dsh` loads on DeepSeek Harness 0.1.2 ([#1310]).** 0.1.2 retired
  `@deepseek-ai/dsh-client-runtime`, which the plugin still required, and that
  one stale module id took the whole dsh UI down with "Failed to load plugins".
  The plugin now imports `defineStore` from `@deepseek-ai/dsh-client-store`.
- **The published profile schema matches the loader ([#1308]).** It no longer
  requires the retired `templates` field or accepts `workflows.*.template`.
- **Decision IDs and ledger writes preserve episode identity and concurrent
  updates ([#1433], [#1483]).** Harness-owned IDs are normalized rather than
  trusting model-supplied episode IDs, and read/modify/write operations hold a
  cross-process ledger lock.
- **Artifact reads and interrupted writes preserve complete data
  ([#1499], [#1500], [#1506]).** Git artifact reads stay on one fetched commit;
  canonical bars and fallback brief files use atomic writes.
- **Market-data failures remain distinguishable from valid data
  ([#1124], [#1130], [#1397], [#1505]).** Degraded quotes retain quality labels,
  HK peer discovery uses the working industry endpoint, benchmark fetch errors
  are reported, and non-positive closes no longer crash regime calculations.

## [0.1.9] — 2026-08-27

Refresh release: same version train for the Python package and the DSH
plugin; the plugin's published tree is unchanged from 0.1.8 (the desk's
Decision Mind UI work landed in the data plane, not the npm package).

### Changed

- **Breakout is now a third evidence family for add authority ([#1086]).** A
  confirmed, un-overheated 20-day breakout counts as an independent family;
  any two families authorise a capped exploration slice, while validated
  tranches still require decision-usable evidence on both the price and the
  information side. The README wording was aligned with the shipped behaviour.
- **Earnings quality requires at least four comparable periods on every
  cadence ([#1097]),** matching the documented contract (annual filers now need
  four fiscal years).
- **The thesis registry is a pure kill-switch ([#1085]):** an `intact` thesis
  sizes exactly like an undocumented one, and only `broken` / `damaged` /
  `weakening` states reduce tranches. The empty `min(x, x)` identity was
  removed and a test pins the subtract-only semantics.

### Added

- **`add_alpha_walkforward` now splits fills by price structure and volatility
  regime ([#1107])** — measurement only, no behaviour change.

## [0.1.8] — 2026-08-17

The Python package's code is identical to 0.1.7. This version exists to ship the
plugin: `clawock-dsh` is the release.

### Fixed

- **The Decision Mind plugin rendered the same four copy/verdict
  misrepresentations the dashboard card fixed in #742 — written by hand on that
  side, so fixing one side never fixed the other ([#741]).** `execution.status`
  is the *plan's* self-report, not the fill's outcome, yet it headed the fill's
  timeline node as 执行/未执行 —「未执行」on a completed buy read as a flat
  contradiction. The 盈亏 label loaded two different quantities (this fill's
  realized money and the whole position's floating percent) into one word. The
  pairing was called 挂接决策, jargon that implied evidence the data did not
  carry. The T+1 chip only showed a verdict for `action === 'sell'`, silently
  dropping cut/trim/trim_on_rebound. Now the fill node is 真实成交 with the
  plan-vs-fill relation stated as 与计划同向/反向 (`alignment`, host-computed;
  live data is 22/40 reversals), `execution.status` survives only as a labelled
  账本自评 chip, the P&L node splits into 本笔已实现 vs 该持仓当前浮动（非本笔),
  pairing reads 有当日计划/无当日计划, every header stat shows the denominator
  it is a fraction of (判出 X/Y 笔卖出, not a buy-and-sell-mixed total), and
  unjudged fills say T+1 未判 instead of lying by omission. The browser bundle
  keeps no second copy of the action set — `side` is computed host-side — and
  the alignment/action-set/breach-strip rules are now pinned against the
  dashboard half in `tests/test_decision_trace_parity.py`, which previously
  claimed to pin them without doing so. ([#744])

## [0.1.7] — 2026-08-17

The Python package's code is identical to 0.1.6. This version exists to ship the
plugin: `clawock-dsh` is the release.

### Fixed

- **`clawock-dsh` on npm was a different build than its version number
  claimed.** npm's `latest` was 0.1.5 for a day, whose
  tarball is the pre-#708 layout — `client.js` at the root, no
  `lib/typert.*`, no `./typert` or `./remote` export, no `zod` dependency —
  so `dsh plugin add clawock-dsh` installed a plugin that registers and then
  shows no data. The two tag-triggered 0.1.6 publishes died inside
  npm itself (`Exit handler never called!`): the plugin's `package-lock.json` had been
  regenerated on a machine behind a mirror registry, so all 169 `resolved`
  URLs pointed at a host the GitHub runner cannot reach and every fetch
  stalled through npm's retry ladder. The lockfile is back on
  registry.npmjs.org and the publish job pins the npm that does the publishing
  and records which registry it used; with those in place a manual npm-only run
  did land 0.1.6 on 2026-08-17 at 06:16Z, so the registry was already correct
  before this version. What 0.1.7 adds is the part that makes that claim
  checkable rather than assumed: because "publish exited 0" was never evidence,
  publishing now downloads the registry copy back and asserts file-for-file,
  export-for-export and dependency-for-dependency that it is what was packed.
  ([#732], [#728])

### Changed

- **The DSH plugin follows the official Harness client rules instead of a
  reverse-engineered shape.** Styles ship as CSS Modules whose
  `<style data-plugin="clawock-dsh">` tag the module loader owns and removes on
  unload, so nothing touches `document` while the bundle is loading; the UI
  store is a `createDecisionMindStore()` factory called inside `apply` rather
  than a module-level singleton shared across plugin reloads; the trace cache
  lives in the plugin instance and reaches the view through its props; the
  scroll container comes from an element ref instead of a global selector; and
  the browser bundle carries no business `any` — it consumes the same wire
  types the host declares. The generated Typert reflection is now emitted by
  the official generator running in place over the real source tree (the
  package moved to `examples/dsh/packages/clawock-dsh` because rc.6 discovers
  packages only under a workspace root's `packages/`), the build is
  reproducible, and CI rebuilds `lib/` on every plugin change and fails if the
  committed artifacts differ. ([#729], [#730], [#731])
- **Installing the plugin from a checkout goes through the official
  installer.** `ops/host/install_dsh_plugin.sh` packs the package and hands the
  tarball to `dsh plugin --profile web add`, which installs it the way a
  registry package is installed and reconciles the profile's bundle rows
  itself. It no longer hand-copies a source directory and hand-edits the
  profile manifest — a directory spec is only *linked*, which is how a plugin
  dependency went uninstalled and crash-looped dsh in the first place. The
  tarball's file name carries a content hash, because pnpm keys a `file:`
  tarball by path and would otherwise serve the previous build from its store
  while every step reported success. ([#731])

## [0.1.6] — 2026-08-17

### Fixed

- **The `clawock-dsh` plugin marked T+1 against a price the rest of the system
  had already disowned.** It read `current_price` out of the portfolio
  snapshots, a field whose vintage follows whichever job wrote it — measured
  across 15 snapshots on one ticker it was the previous close 7 times, that
  day's close 3 times and an intraday print 5 times, and it is carried forward
  once a position closes (one ticker sat frozen at 213 for five sessions while
  its real closes ran 222.32 / 220.61 / 223.47 / 219.51 / 215.33). Settlement
  moved to the canonical `memory/bars/` store for exactly this reason; the
  panel had not followed. On the live book 82% of T+1 deltas disagreed with the
  canonical close and 10 verdicts inverted outright. T+1 now reads
  `memory/bars/<ticker>.json`, and a fill with no canonical bar shows no
  verdict rather than falling back. ([#717], [#719])
- **"T+1" was not T+1 for most fills.** The close was whichever snapshot
  happened to come next, with no ceiling, so fills predating the snapshot
  series were marked against a close up to 144 days later — still labelled
  T+1. A close is now only a T+1 verdict when it lands within four calendar
  days (a Friday fill settles against Monday; one holiday makes four), and the
  scorecard renders the denominator it is computed over. ([#710], [#716])
- **One dead zone, applied everywhere.** The verdict text, the trace node and
  the result chip each carried their own threshold, so a sell at +0.5% rendered
  a grey "持平" chip next to a red node, and a buy at exactly 0% was painted
  green while the text read 跌. The reading is now decided once, host-side, and
  the client only maps it to CSS. ([#713], [#716])
- **`decision_packet_summary` refused to run once the book reached ten
  holdings.** The whole-book summary and a single-ticker section query shared
  one 24KB budget, but the summary is O(holdings) — it crossed the line at
  33,543 bytes and exited non-zero. It is the brief's resident input, so the
  brief had no way into its own analysis. The summary now has its own budget
  and reports how close it is to it. ([#723], [#724])
- **A conversation-source ledger row could take down anything that read the
  ledger.** Rows written by the decision-mind path carry `decided_at` and no
  `created_at` / `plan_date`; two readers subscripted those keys directly, so
  the first such row made episode assignment raise `KeyError` — discarding an
  already-generated brief — and turned the README metrics refresh red every
  night. Both readers now route mind rows the way the validator already did.
  ([#718], [#720])
- **The canonical bar store started only at 2026-05-01**, so fills older than
  that had no close to settle against. It now starts 2025-12-01, a month before
  the oldest recorded fill. ([#719])

### Added

- **`ops/host/install_dsh_plugin.sh`** installs the DSH plugin with its runtime
  dependencies and verifies every export entry imports before handing it to the
  harness. The previous path linked the source directory into the profile
  without ever installing its dependencies, so the first plugin release to
  declare one could not load at all. ([#709], [#716])
- **A packaged-install contract test** (`tests/dsh_plugin_package_contract.mjs`)
  packs `clawock-dsh`, installs the tarball into an empty project and imports
  each export entry, which is the only place a declared-but-never-installed
  dependency is visible. ([#709], [#716])
- **`config/intraday-delivery.json`** switches intraday delivery between the
  semantic-delta receipts and a full block on every slot. Absent, unreadable or
  ambiguous configuration keeps the reviewed default. ([#726])

## [0.1.5] — 2026-08-16

### Fixed

- **The `clawock-dsh` DSH plugin's T+1 result color was inverted for sell
  actions.** It applied one sign rule to every action, so a rising price after
  a *sell* (a loss for the seller — 卖飞) rendered green, and a falling price
  after a *buy* rendered green too. The color is now action-aware: rising is
  good (green) for a buyer, bad (red) for a seller, and vice versa. ([#665])

### Added

- **`clawock record --source <harness>`** is now the single write path for the
  decision-mind ledger (`memory/decisions.jsonl`); every harness (OpenClaw,
  Claude, Codex, DSH, CLI) tags its own conversational judgments through it
  instead of hand-writing JSONL, and `validate_decision` accepts the resulting
  schema-version-0 records from any of them. ([#661], [#662])
- **The DSH plugin's Decision Studio tab is now a single "决策轨迹" (decision
  trace) timeline** built from real trade fills, not a separate, disconnected
  ledger view: each row pairs an actual execution with its T+1 result chip and
  expands into the plan → execution → outcome sequence. It renders only the
  most recent activity by default, with a "show all" control for the rest.
  ([#676], [#684])

## [0.1.4] — 2026-08-16

### Fixed

- **Harness-agnostic examples and the `clawock-dsh` skill now match the real
  validator.** The tutorial taught `--artifact decision=...`, a six-field
  decision shape and a fixed `.clawock/work/request.json` path; the validator
  requires the artifact to be named `decision.json`, nine top-level fields
  (schema_version / workflow / decision_id / as_of / subject / evidence /
  debate / thesis / decision) and the `<run_id>`-scoped request file
  `prepare` actually writes. The examples were rewritten against the pack's
  `decision.example.json` and the whole prepare → decision.json → publish
  loop is verified end-to-end. (`clawock-dsh` npm package bumped to 0.1.4.)
- **No more double-writer races on a missing brief.** The 09:05 watchdog no
  longer queues a local re-run and the off-host fallback at the same time —
  two LLMs writing the same artifacts produced duplicate WeChat/Telegram
  pushes. The re-run is now evidence-gated (a run that ended OK today does not
  stack another queue entry).
- **Report delivery gaps are now named.** When a postflight sender dies
  mid-send (claim present, no completion marker), the watchdog says "WeChat
  delivery unconfirmed" out loud instead of silently only mirroring Telegram.
- **User risk overrides settle the ledger.** An overridden risk_rule cut is
  settled (`execution.status=overridden_by_user`) instead of accumulating as
  `unknown` forever and flooding the open queue when the override TTL expires.
- **The 30-bar data-quality gate is restored.** The short-history fallback now
  requires a registry `listing_date` within 45 days, so a mature name with a
  partial feed can no longer enter the universe with half a signal set.

### Changed

- The AI watch list (智谱 / 迅策) now rides the brief's `market` bundle — the
  model boundary can actually read it — and its thresholds
  (`opportunity_near_pct`, `early_no_chase_zscore`) moved into
  `add-alpha-policy.json` as a single source shared with the intraday radar.
- Intraday slots fetch each code once per slot instead of three times
  (~540 → ~180 requests/day).
- Intraday push gating: opportunity/early-trend sub-state flips around a price
  threshold no longer retrigger a full push every slot.

## [0.1.3] — 2026-08-15

### Added

- **Harness-agnostic decision contract.** The workflow is files + CLI, so the
  same decision run works from a pure CLI, an OpenClaw skill, a Claude Code
  instruction, a Codex `AGENTS.md`, or a DeepSeek Harness agent — see
  `examples/harness-agnostic/` (each runnable, executed by `release.yml`).
- **`clawock-dsh` skill package on npm.** DSH users install one command:
  `dsh plugin --profile web add clawock-dsh`. A pure `dsh.skills` package (no
  Node code) that walks the agent through prepare → `decision.json` → publish.
- **README rewritten around the live record.** First-line hook (90 days live,
  −15.95%, every loss on the page), four-line scorecard reconciliation
  (ledger / directional hit / shadow portfolio / real account), reproducible
  auditing (`clawock audit-resettle`), and the influencer radar (Trump /
  Musk) now documented in both languages. Live numbers are maintained by
  `ops/growth/refresh_readme_metrics.py` placeholders, refreshed weekly by CI.
- `ops/publish/publish_dsh_plugin.sh` — single entry point for publishing the
  npm side of a release, shared by `release.yml` and manual bumps.

### Changed

- README.zh.md and README.md now share a locked 12-section structure (CI
  parity tests); the information-layer tables are checked against
  `config/information-layers.json` and the per-run block counts against the
  preflights themselves.

## [Unreleased]

### Added

- `clawock.providers.openclaw.run_cron_job(job_id)` asks the runtime to run a scheduled job now, reporting `(ok, output)` like the rest of the adapter instead of raising. It exists because the runtime's transient retry is budgeted by a `consecutiveErrors` counter that only resets on success, so a job scheduled once a day loses its retry after three bad days and needs recovery driven from outside the scheduler (#493).

### Changed

- Harness phases, strategies, scheduling, watchdogs, automation and providers
  now have one executable owner: the root `clawock` distribution. KCNyu is a
  declarative profile plus workspace resources/state; the repository-only
  `clawock-kcnyu` distribution, entry-point bridge and `CLAWOCK_INSTANCE`
  selector are removed (#536, #537, #538, #539).
- The command catalog the README links moved to `docs/reference/commands.md` — named after the deleted `scripts/` directory before — and its inventory is now generated from the distribution's CLI and standalone-command registries instead of being hand-maintained, so it lists every installed command (#489). The old path stays as a pointer because published releases link it.

## [0.1.2] — 2026-08-11

Mostly documentation and repository policy. It is a release because `README.md`
is shipped verbatim as the PyPI `long_description`, and a published page cannot
be re-rendered — the same reason 0.1.1 existed.

### Fixed

- The numeric provenance advisory now recognises `%`, `pp`, `x`/`×` and `σ`, and
  matches context per unit rather than against one flat set of numbers, so a
  figure like `2.3x` is no longer waved through by a match on an unrelated
  quantity. The intraday insights sidecar is normalised before publication:
  model-owned narrative is kept, the `generated_at` stamp is the harness's own
  UTC clock, and a missing or malformed sidecar stays warn-only so report
  delivery is not held hostage to it. ([#485])
- The README's widest claim about the system — "26 fetch and compute modules
  across 8 layers" — had no artifact behind it and had survived #429, which
  moved every module it counted. The catalog is now
  `config/information-layers.json`: every packaged command sits in exactly one
  layer or on an exclusion list with the reason it is not information
  collection, and the tables in both READMEs are checked against it. The
  partition covers both distributions' command registries, so nothing counted
  can be typed by hand. Re-derived, the count is 39, and two layer names that no
  longer described their members were corrected. ([#476])

### Added

- `SECURITY.md` naming GitHub private vulnerability reporting — now enabled on
  the repository, so the channel it points at exists — a
  `CONTRIBUTING.md` stating which parts of the repository can accept a patch
  (the package can; the live book cannot), and a bug-report issue template.
  Installable packages need a disclosure channel; a repository someone only
  reads does not. ([#477])
- The runtime-coupling ratchet now also enumerates shell entry points naming the
  live host, against a per-file allowlist with a reason each. Its Python count
  stays 0, and the claim now states what it covers. ([#478])

## [0.1.1] — 2026-08-10

### Fixed

- The PyPI project page rendered six broken images, including the logo and the
  hero card — the first two things a visitor saw. `pyproject.toml` ships
  `README.md` verbatim as `long_description`, and PyPI has no repository to
  resolve a relative path against. Every asset and document reference in the
  README is now absolute. An already-published version cannot be re-rendered, so
  this needed a new release rather than a fix in place. ([#468])
- The instance package restated its version as a literal, so the 0.1.1 build
  would have announced 0.1.0. It reads `importlib.metadata` now, and the two
  distributions' versions are checked against each other. ([#469])

## [0.1.0] — 2026-08-10

First release. `pip install clawock` gets the runtime-neutral decision-workflow
package: the lifecycle CLI (`clawock init` → `run prepare` → `run publish`),
packaged workflows installable as Agent Skills, the context/tool contracts,
generation-pinned artifact publication with receipts, and the deterministic
portfolio, market-data, decision and evidence domains.

Published through GitHub trusted publishing, with no API token. Before it
uploads, the release job installs the exact artifact into a clean virtualenv
under `env -i` — no checkout, no runtime, no workspace, no inherited
environment — and completes one full run. ([#436], [#379])

[#379]: https://github.com/KCNyu/clawock/issues/379
[#436]: https://github.com/KCNyu/clawock/pull/436
[#468]: https://github.com/KCNyu/clawock/pull/468
[#469]: https://github.com/KCNyu/clawock/pull/469
[#476]: https://github.com/KCNyu/clawock/issues/476
[#485]: https://github.com/KCNyu/clawock/pull/485
[#477]: https://github.com/KCNyu/clawock/issues/477
[#478]: https://github.com/KCNyu/clawock/issues/478
[#661]: https://github.com/KCNyu/clawock/pull/661
[#662]: https://github.com/KCNyu/clawock/pull/662
[#665]: https://github.com/KCNyu/clawock/issues/665
[#676]: https://github.com/KCNyu/clawock/pull/676
[#684]: https://github.com/KCNyu/clawock/pull/684
[Unreleased]: https://github.com/KCNyu/clawock/compare/v0.1.8...HEAD
[0.1.8]: https://github.com/KCNyu/clawock/compare/v0.1.7...v0.1.8
[#741]: https://github.com/KCNyu/clawock/issues/741
[#744]: https://github.com/KCNyu/clawock/pull/744
[0.1.4]: https://github.com/KCNyu/clawock/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/KCNyu/clawock/compare/v0.1.2...v0.1.3
[0.1.7]: https://github.com/KCNyu/clawock/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/KCNyu/clawock/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/KCNyu/clawock/compare/v0.1.4...v0.1.5
[0.1.2]: https://github.com/KCNyu/clawock/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/KCNyu/clawock/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/KCNyu/clawock/releases/tag/v0.1.0
[#709]: https://github.com/KCNyu/clawock/issues/709
[#710]: https://github.com/KCNyu/clawock/issues/710
[#713]: https://github.com/KCNyu/clawock/issues/713
[#716]: https://github.com/KCNyu/clawock/pull/716
[#717]: https://github.com/KCNyu/clawock/issues/717
[#718]: https://github.com/KCNyu/clawock/issues/718
[#719]: https://github.com/KCNyu/clawock/pull/719
[#720]: https://github.com/KCNyu/clawock/pull/720
[#723]: https://github.com/KCNyu/clawock/pull/723
[#724]: https://github.com/KCNyu/clawock/pull/724
[#726]: https://github.com/KCNyu/clawock/pull/726
[#728]: https://github.com/KCNyu/clawock/pull/728
[#729]: https://github.com/KCNyu/clawock/issues/729
[#730]: https://github.com/KCNyu/clawock/issues/730
[#731]: https://github.com/KCNyu/clawock/issues/731
[#732]: https://github.com/KCNyu/clawock/issues/732
[#1162]: https://github.com/KCNyu/clawock/issues/1162
[#1165]: https://github.com/KCNyu/clawock/issues/1165
[#1186]: https://github.com/KCNyu/clawock/issues/1186
[#1202]: https://github.com/KCNyu/clawock/pull/1202
[#1232]: https://github.com/KCNyu/clawock/pull/1232
[#1234]: https://github.com/KCNyu/clawock/pull/1234
[#1279]: https://github.com/KCNyu/clawock/issues/1279
[#1310]: https://github.com/KCNyu/clawock/pull/1310
[#1321]: https://github.com/KCNyu/clawock/issues/1321
[#1325]: https://github.com/KCNyu/clawock/issues/1325
[#1429]: https://github.com/KCNyu/clawock/pull/1429
[#1480]: https://github.com/KCNyu/clawock/pull/1480
[#1486]: https://github.com/KCNyu/clawock/pull/1486
[#1124]: https://github.com/KCNyu/clawock/pull/1124
[#1127]: https://github.com/KCNyu/clawock/pull/1127
[#1128]: https://github.com/KCNyu/clawock/pull/1128
[#1129]: https://github.com/KCNyu/clawock/pull/1129
[#1130]: https://github.com/KCNyu/clawock/pull/1130
[#1131]: https://github.com/KCNyu/clawock/pull/1131
[#1197]: https://github.com/KCNyu/clawock/pull/1197
[#1199]: https://github.com/KCNyu/clawock/pull/1199
[#1200]: https://github.com/KCNyu/clawock/pull/1200
[#1201]: https://github.com/KCNyu/clawock/pull/1201
[#1203]: https://github.com/KCNyu/clawock/pull/1203
[#1204]: https://github.com/KCNyu/clawock/pull/1204
[#1205]: https://github.com/KCNyu/clawock/pull/1205
[#1208]: https://github.com/KCNyu/clawock/pull/1208
[#1218]: https://github.com/KCNyu/clawock/pull/1218
[#1236]: https://github.com/KCNyu/clawock/pull/1236
[#1239]: https://github.com/KCNyu/clawock/pull/1239
[#1254]: https://github.com/KCNyu/clawock/pull/1254
[#1308]: https://github.com/KCNyu/clawock/pull/1308
[#1341]: https://github.com/KCNyu/clawock/pull/1341
[#1374]: https://github.com/KCNyu/clawock/pull/1374
[#1397]: https://github.com/KCNyu/clawock/pull/1397
[#1433]: https://github.com/KCNyu/clawock/pull/1433
[#1483]: https://github.com/KCNyu/clawock/pull/1483
[#1488]: https://github.com/KCNyu/clawock/pull/1488
[#1499]: https://github.com/KCNyu/clawock/pull/1499
[#1500]: https://github.com/KCNyu/clawock/pull/1500
[#1505]: https://github.com/KCNyu/clawock/pull/1505
[#1506]: https://github.com/KCNyu/clawock/pull/1506
[#1206]: https://github.com/KCNyu/clawock/pull/1206
[#1267]: https://github.com/KCNyu/clawock/pull/1267
[#1443]: https://github.com/KCNyu/clawock/pull/1443
[#1498]: https://github.com/KCNyu/clawock/pull/1498
