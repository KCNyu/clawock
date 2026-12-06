# Google & Antigravity Pro 权益盘点与接入策略

> 核实日期：2026-12-06（HKT）。本页记录本机已核实的 Google AI Pro / Antigravity (`agy`) / Google Cloud 权益清单、接入状态、成本护栏与人工领取步骤。

## 硬约束

1. **`clawock-patrol` 不接入 `agy` 也不接入 Gemini API**：巡检轮次继续独占 `opencode` 免费池，不修改 patrol 排程、轮次或 axes。
2. **零未授权费用**：不开新付费资源、不绑新结算、不代付 $5 预付、不启用会产生月费的云存储配置。
3. **隐私隔离**：Gemini Developer API 免费层条款允许 Google 使用请求/响应改进产品并可能人工审核，只发送公开文本，绝不发送私有记忆、账本或密钥。

## 权益盘点总表

| 权益项 | 分类 | 核实证据（2026-12-06） | 接入状态 |
| --- | --- | --- | --- |
| **Antigravity CLI (`agy` Pro)** — Gemini 4 / Orchestrator / Claude 5.5 | 可程序化使用 | `agy models` 列出 20 个模型（11 个 `gemini-4-*` + 3 个 `gemini-pro-orchestrator*` + 6 个 `claude-*-5-5-*`）；实测 `gemini-4-neon-low`、`gemini-pro-orchestrator-neon`、`claude-sonnet-5-5-medium` 均返回 `status: SUCCESS` | **已接入**（`agy-stream.py`、`quota.mjs`、`dispatch.sh`、`run-agent.sh`、`task_queue_ops.py`、`/dispatch-list`） |
| **Gemini Developer API 免费层**（`gen-lang-client-0590440989`） | 可程序化使用 | `billingEnabled: false`，`generativelanguage.googleapis.com` 已开，已有 API Key；实测 `gemini-3.5-flash-lite` 与 `gemini-flash-lite-latest` 返回 `200 OK` | **已接入**（`ops/host/google-benefits/gemini_free_batch.py`，仅用于非 patrol、非私有文本的批量分类/摘要） |
| **BigQuery 账单导出**（`clawock:billing_export`，`asia-east1`） | 可程序化使用 | 已存在标准表 `gcp_billing_export_v1_016A15_562508_EC0FC6` 与详细表；1 TiB/月免费扫描 + HKD 8/月预算告警已开启 | **已接入**（`ops/host/google-benefits/gcp_cost_guard.py billing-summary`，默认 dry-run + 10 MiB 扫描上限） |
| **Google Cloud Storage (GCS) 异地备份** | 需评估（免费仅限美区） | `clawock` 已开 Storage API、0 个存储桶；Always Free 5 GiB 仅限 `us-east1`/`us-west1`/`us-central1`，亚洲区从首字节计费 | **仅 dry-run 评估**（`gcp_cost_guard.py gcs-backup-dry-run`，不建桶、不产生月费） |
| **Google AI Pro $10/月 Cloud Credits**（经 Google Developer Program / AI Studio） | **需人工领取** | 需浏览器登录 `aistudio.google.com` 并确认 $5 预付开通 Cloud Billing（credits 优先扣减，有效期 12 个月） | **未领取（报 NEEDS）** |
| **Google AI Pro 1,000/月消费端 AI Credits** | 不可程序化当 API | 仅限 Antigravity / Flow / Gemini App 消费端超额使用，不能转作 Gemini API 费用 | **不接** |
| **Google Search Console / Maps / Discovery Engine**（`clawock`） | 已有存量使用 | 已有 Maps API（Places/Static Maps/Routes/Maps Tools）与 Search Console，维持现有免费余量内使用 | **维持现状**（不新增付费调用） |
| **Google One 2TB/5TB 存储 / NotebookLM / Workspace Gemini** | 无适配 API | 无官方自动化 API 可安全接入 clawock ops 链路 | **不接** |

Gemini 免费批处理先用 `gcloud` 核实目标项目的 `billingEnabled=false`，再从同一项目读取 API key。仅配置环境变量 `GEMINI_API_KEY` 无法运行真实请求。用 `--dry-run` 可离线验证输入。

## `agy` Pro 权益与防浪费路由策略

### 1. 模型目录与独立配额组

- **`Gemini Models` 配额组**（共享 `gemini-5h` 5 小时窗 + `gemini-weekly` 周窗）：
  - `gemini-4`：`gemini-4-neon-{low,medium,high,xhigh}`（首选）、`gemini-4-carbon-{low,medium,high}`（无 `xhigh`）、`gemini-4-hydrogen-{low,medium,high,xhigh}`
  - `orchestrator`：`gemini-pro-orchestrator-neon`、`gemini-pro-orchestrator`、`gemini-pro-orchestrator-argon`（无 `--effort` 后缀）
- **`Claude and GPT models` (`3p`) 配额组**（独立 `3p-5h` 5 小时窗 + `3p-weekly` 周窗；未消耗时 `reset_time` 为 `1970-01-01T00:00:00Z`，首次调用后激活重置计时）：
  - `claude-5.5`：`claude-opus-5-5-{low,medium,high}`、`claude-sonnet-5-5-{low,medium,high}`
- **严格隔离**：`3p` 额度不计入 Gemini 限额，`quota-reset --model <id>` 只查当前模型所属配额组的重置时间。

### 2. 按工作类型默认路由（`dispatch.sh agy --task-type <kind>`）

| 任务类型 | 默认模型 | 配额组 | 偏紧时降档 / 跨组切换策略 |
| --- | --- | --- | --- |
| `light` / `docs` / `check`（非 patrol 轻量检查/文档） | `gemini-4-neon-low`（或 `medium`） | `gemini` | 维持最低 Gemini 档位 |
| `code` / `issue`（issue 修复/代码实现） | `gemini-4-neon-high` | `gemini` | Gemini 5h 剩余 ≤ 25% 或周剩余 ≤ 20% 时：若 3P 双窗 ≥ 50% 则切 `claude-sonnet-5-5-high`，否则降档至 `gemini-4-neon-medium`/`low` |
| `review` / `arch`（架构设计/代码评审） | `claude-opus-5-5-high` | `3p` | 3P 5h 剩余 ≤ 25% 或周剩余 ≤ 20% 时：若 Gemini 双窗 ≥ 50% 则切 `gemini-pro-orchestrator-neon`，否则降档至 `claude-sonnet-5-5-medium` |
| `patrol` / `clawock-patrol` | **拒绝接入** | — | 硬约束：继续独占 `opencode` 免费池 |

路由只在两个窗口都可读且都达到健康阈值时认定该配额组健康。任何一个可读窗口达到偏紧阈值都可触发降档。目录没有符合条件的备用模型时，`--task-type` 会提示并仅使用主模型。可用 `--fallback-models` 明确指定不同的备用模型。

## 需人工领取：$10/月 Google Cloud Credits（AI Studio / GDP）

1. 使用已开通 Google AI Pro 的订阅账号登录 [Google AI Studio](https://aistudio.google.com/)（或在 [Google Developer Program](https://developers.google.com/program) 查看 Pro 权益页）。
2. 在 AI Studio 侧栏 / Billing 页面点击领取 Google AI Pro 每月 $10 GenAI / Cloud Credits。
3. 按页面提示确认绑定预付 Cloud Billing（首次需约 $5 预付激活，月度 $10 credits 优先抵扣且每笔有效期 12 个月，不会先扣预付余额）。
4. 领取完成后，可按需选择是否为独立项目开启带预算上限（如 $8/月告警）的 Gemini API 付费层；未领取前本机所有脚本均强制锁定未结算的 `gen-lang-client-0590440989` 免费层。
