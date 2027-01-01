# Tool operations reference

按当前任务查相应章节。部署实例的 `TOOLS.md` 提供本地入口；通用技能和启动规则见 [bootstrap context](../architecture/bootstrap-context.md)。

## 公共发布层（仓库 = `github.com/KCNyu/clawock`）

- 产品代码在公开仓库的 `master` 分支。Dashboard 和简报从 [data plane](../architecture/data-plane.md) 读取已发布的完整代次。
- [Dashboard](https://kcnyu.github.io/clawock/) 和 [Briefs](https://kcnyu.github.io/clawock/briefs.html) 由 Pages 提供。
- `site/_layouts/default.html` 给 markdown 页面统一样式（`site/briefs.md` 等）；dashboard 自身由 `site/index.html` + `site/assets/{css,js}` 构成
- [Pages workflow](../../.github/workflows/pages.yml) 定义站点构建和数据发布触发条件。

### GitHub Actions 分工

| Workflow | 触发 | 写文件 | 备注 |
|---|---|---|---|
| `ci.yml` | push to master + 每个 PR + 周六 03:41 UTC | (read-only) | 合并后的 lint/actionlint、schema/import/pytest、CodeQL；按 `ops/ci/push_scope.py` 分类决定跑哪些 job。只改账本（`BOOK_GLOBS`：portfolio.json、计划、决策账本、EOD 归档）的 push 走 `book` lane：数据闸全跑、pytest 只跑 `-m book`（读真实账本的测试），不跑全量 |
| `dashboard-artifact-gate.yml` | `repository_dispatch: data-plane-published` | (read-only) | 与 `pages.yml` 同一事件，GitHub runner 上零依赖校验发布到 data 分支的首屏 payload；只有语义变了的一代才会派发（时钟字段、以及内容摘要未变的 `code_commit`/`source_ref` 指针按 `config/dashboard-outputs.json` 不算变化） |
| `pages.yml` | 站点/数据 push + `data-plane-published` | (Pages) | 部署 GitHub Pages；并发组 `pages` 排队不取消 |
| `weekly-health.yml` | 周日 20:17 UTC | (read-only) | 综合健康检查（含公网数据源活体） |
| `eod-archive.yml` | 周五 22:00 UTC | `memory/archive/eod-history.csv` | 每周持仓快照 audit trail |
| `sentiment-scan.yml` | 周日–四 21:30 + 21:55 UTC | `assets/data/sentiment.json` + `factor-snapshots/sentiment/` | 05:30 HKT 盘前 Google News 扫描；21:55 为失败/取消重试；已有本周期有效产物则排程跳过 |
| `macro-scan.yml` | 周日–四 21:45 + 21:55 UTC | `assets/data/macro.json` + `factor-snapshots/macro/` | 05:45 HKT 盘前宏观扫描；21:55 为失败/取消重试；已有本周期有效产物则排程跳过 |
| `brief-fallback.yml` | 工作日 00:25/00:47/01:09 UTC + 周三 04:23 彩排；host watchdog 09:05 HKT dispatch | brief/plan + harness 产物 | 主 brief 缺失且未晚于 10:00 HKT 才由远端 LLM 接管 |
| `weekly-review.yml` | 周日 14:00 UTC (22:00 HKT) | `memory/weekly/{ISO-week}.md` | MiniMax-M3.1-Flash 周复盘（无回退模型） |
| `news-digest.yml` | 工作日 13:00 UTC (21:00 HKT) | `assets/data/us_news_digest.json` | 美股开盘前 48h 新闻提炼 |
| `influencer-scan.yml` | 周日–四 21:40 + 工作日 12:50 UTC | `assets/data/influencer_feed.json` | 盘前 + 美股盘前两班影响力雷达（Trump 原帖 / Musk 报道 / ARK 日度调仓 / Serenity 报道 / 段永平·洪灏·Burry·Pelosi 报道，8 源） |
| `cron-health.yml` | 周一–六 09:17 UTC (17:17 HKT) | (read-only) | 用 tracked cron contract + HKT commit date 巡检漏跑 |
| `screenshot-refresh.yml` | 周日 22:00 UTC | `site/assets/social-card.png` + `site/assets/shadow-backtest.png` + `site/assets/books.svg` / `books-narrow.svg` + README 的 `CW_M` 数字 | 每周刷新社交卡里的 Hero 截图和实时战绩图；`ops/growth/refresh_readme_metrics.py` 只更新 README 的 `CW_M` 数字与 `assets/data/readme_metrics.json`，美股/港股分账盈亏卡由 workflow 的独立 Redraw 步骤直接跑 `site/tools/build_readme_book_charts.py`（`--data-plane data-plane/assets/data`）从 data-plane 的 `dashboard.json` 重画；`site/assets/dashboard.gif` 只在手动 dispatch 时生成，随 `artifact_include` 同步进入 Pages 产物 |
| `repo-traffic.yml` | 周二/六 03:38 UTC | `assets/data/repo-traffic.json` + `schedule-drift.json` | Measurement Capture；漂移按 `config/schedule-punctuality.json` 由 cron-health 判 |
| `seo-visibility.yml` | 周一 06:30 UTC | `assets/data/crawl_visibility*.json` | 每周爬虫/搜索可见度采样 |

宏观/情绪以主机 07:20 HKT dispatch 为盘前刷新入口。两档 GitHub 排程保留作
host-down 兜底与失败/取消重试；`skip_completed_scan.py` 在 `data-write` 锁内的
最新 master checkout 上、采集前验证已有 sidecar。`generated_at` 必须介于 health
card 定义的首次日排程与当前时间之间，且通过原有 coverage validator，才跳过
采集、归档和提交。缺失、坏文件、过期或未来时间戳均允许重试。它不消除 GitHub
排程 run 本身，也不保证主机停机时赶上简报；`schedule-punctuality.json` 继续记录
这一被接受的延迟。dispatch 仍是显式刷新（可用于同周期修复）；原有
`hold_unchanged_sidecar.py` 仍只压掉仅时间戳变化的重扫。Influence 早晚两档是
不同采样周期，保留两次真实更新，不套用盘前兜底闸。回滚只需撤销该闸，无状态迁移。

**远端 LLM 路径**: 本地市场 cron 与远端 `clawock.automation.llm` 都以 MiniMax-M3.1-Flash 为主；远端**只有 MiniMax 一个 provider**——2026-09-13 起移除了 opencode-go DeepSeek V4 Flash 回退（钱包早已清零，回退腿只会再报一次 401），链上不挂任何按量付费模型。4 个 LLM workflow（news-digest / weekly-review / brief-fallback / influencer-scan）均只从 repo secrets 读 `MINIMAX_API_KEY`，仓库不落 key。

**数据扫描 GH Action 不写 `assets/data/dashboard.json`**，只写各自 sidecar；dashboard
只由 harness postflight（含远端 brief fallback 复用同一 postflight）和 host 上加锁的
`ops/publish/publish_dashboard.sh` 发布。

## Web 搜索 provider

The source policies, quotas, credentials and timestamp semantics are owned by
[data coverage](data-coverage.md#web-搜索-provider). This anchor remains for
published links.

## Task routes

- Commands and arguments: [generated command reference](commands.md), or
  `clawock COMMAND --help`.
- Provider coverage, quote quality and failure semantics: [data coverage](data-coverage.md).
- Lifecycle and delivery: [harness](../architecture/harness.md); intraday-specific
  rules: [intraday agent](../architecture/intraday-agent.md).
- Scheduled reports, watchdogs and receipts: [scheduler operations](#scheduler-operations).
- Follow the deployment’s registry policy for skill installation.
- Trades: record broker truth and `holdings[].trades[]`, then `clawock reconcile`.
  Holdings and closed names are read from `portfolio.json`, never copied here.

## 数据源清单（当前约定）

Source contracts now live in [data coverage](data-coverage.md). This compatibility
anchor keeps older workspace routes usable.

## Scheduler operations

| Question | Source |
| --- | --- |
| Which jobs, slots, seasonal schedules, runners and watchdogs are declared? | [Schedule contract](../../config/cron-schedules.json). Render a timetable with `python3 ops/host/generate_cron_docs.py --stdout`. |
| Which instructions and stage commands does a scheduled job use? | The contract selects its [payload template](../../config/cron-payloads). Follow the selected template and its references with the same context ID through prepare and submit. Use the [harness contract](../architecture/harness.md) for stage and recovery semantics. |
| Which scheduler is installed to fire each job? | The live OpenClaw job registry and host crontab. A host-triggered job can have a disabled OpenClaw identity while the host continues to fire it. |
| Did the slot run, publish and deliver? | Read the host runner ledger for execution, then the [receipt readers](../architecture/data-plane.md#receipt-readers) for same-slot publication and delivery. A watchdog recovery and a failed primary run can both be recorded for one slot. |

Run these checks from the live checkout with its runtime workspace selected.

```bash
python3 ops/host/sync_report_schedules.py
python3 ops/host/sync_cron_payloads.py --json
python3 ops/host/sync_us_cron_dst.py --json
bash ops/host/check_crons.sh 20
```

The first three commands plan reconciliation without writing. Both host writers use
`sync_report_schedules.write_crontab` for an exclusive backup, a comparison
with the original and full readback. The DST planner owns seasonal changes
and watchdogs. The host planner
covers the report-run entries managed by the contract. Read the host crontab
and the watchdog mapping for the other entries. The history command combines
OpenClaw jobs. For a host-triggered slot use its declared ledger path, then
match the slot and generation to the outcome and delivery receipts. GitHub
Actions schedules are owned by their workflow files.

Both payload and seasonal sync recheck job identity, running state and the
planned schedule before a schedule edit, then read back the exact slot before
continuing. Seasonal sync also checks for concurrent crontab changes before
installing and replans both schedulers after applying. A failed check can leave
earlier edits in place. Replan without `--apply` before retrying. Dashboard-only
mode checks just its host row.

The host report reconciler also compares the prior crontab immediately before
install, checks the exact readback and replans before invoking payload sync
at the same timestamp. These writes are separate. For a custom contract use
`--skip-openclaw` on apply because payload sync loads the default contract.
On failure compare the current table with the private `logs/crontab.bak.*`
snapshot. Restore only the affected rows, preserve concurrent changes and run
both read-only checks again.

## 报告投递重试

普通报告的本地网关就绪检查最多等 3 秒。子进程明确返回提交前握手超时且单次预算至少 15 秒时，允许一次新连接，记录 `report-gateway-reconnect`。握手仍失败时沿用 CLI 回退，记录 `report-gateway-fallback`。按 `event_id` 和渠道关联最终 `notification-send`。父进程超时或已提交后丢失回执仍按未知处理，不自动重发。Telegram 明确报告 sendMessage 网络失败时，既有第二次尝试的等待上限为 2 秒。单次发送、紧急通知和派发通知保持原策略。
