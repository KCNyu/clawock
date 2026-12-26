# Google & Antigravity Pro 权益盘点与接入策略

> 核实日期：2026-12-26（HKT）。本页记录本机已核实的 Google AI Pro / Antigravity (`agy`) / Google Cloud 权益清单、接入状态、成本护栏与预算告警配置。

## 硬约束

1. **`clawock-patrol` 不接入 `agy` 也不接入 Gemini / Vertex AI**：巡检轮次继续独占 `opencode` 免费池，不修改 patrol 排程、轮次或 axes。
2. **零未授权超支**：不绑新结算卡、不代付预付、不启用未经确认的常驻收费资源；付费赠金调用必须显式 `--execute`、校验目标结算账户、受单次美元硬上限与全账户预算告警保护。
3. **隐私隔离**：外部 AI API（含 Gemini 免费层与 Vertex AI 批处理）均严格限制为**公开文本**，绝不发送私有记忆、账本、决策记录或密钥。

## 权益盘点总表

| 权益项 | 分类 | 核实证据（2026-12-26） | 接入状态 |
| --- | --- | --- | --- |
| **Antigravity CLI (`agy` Pro)** — Gemini 4 / Orchestrator / Claude 5.5 | 可程序化使用 | `agy models` 列出 20 个模型（11 个 `gemini-4-*` + 3 个 `gemini-pro-orchestrator*` + 6 个 `claude-*-5-5-*`）；实测 `gemini-4-neon-low`、`gemini-pro-orchestrator-neon`、`claude-sonnet-5-5-medium` 均返回 `status: SUCCESS` | **已接入**（`agy-stream.py`、`quota.mjs`、`dispatch.sh`、`run-agent.sh`、`task_queue_ops.py`、`/dispatch-list`） |
| **Google AI Pro $10/月 Cloud Credits**（`Google Developer Program premium benefit - CREDIT_TYPE_MONTHLY`） | **已激活 · 可程序化使用** | 结算账户 `016A15-562508-EC0FC6`（HKD，OPEN）已绑定 `clawock` 与 `gen-lang-client-0373464573`；BigQuery 导出实证 `Vertex AI` 费用 100% 由 `CREDIT_TYPE_MONTHLY` 抵扣（前期毛费用 HKD 0.0458、净 HKD 0.00）；公开周复盘英文摘要试点实测 `gemini-3.5-flash`（`thinkingBudget=0`）单篇 ~$0.007–$0.009（月估 ~$0.03–$0.04，占赠金 < 0.5%）；月度赠金按月累积、每笔 12 个月滚动有效（剩余余额无 API，需在 Cloud Console 查看） | **已接入公开批处理与英文周复盘低承诺草稿试点**（`vertex_public_batch.py` + `weekly_en_recap.py`，默认 dry-run、仅读 `origin/data-plane` 公开周复盘、默认仅输出本地 `logs/weekly-en-drafts/` 草稿、不上站点/不默认开定时） |
| **Gemini Developer API 免费层**（`gen-lang-client-0590440989`） | 可程序化使用 | `billingEnabled: false`，`generativelanguage.googleapis.com` 已开，已有 API Key；免 `gcloud` CLI 可经纯 Python REST 验单并读取 Key | **已接入**（`ops/host/google-benefits/gemini_free_batch.py`，仅用于非 patrol、非私有文本的批量分类/摘要） |
| **BigQuery 账单导出 & Budgets 监控**（`clawock:billing_export`，`asia-east1`） | 可程序化使用 | 已存在标准表 `gcp_billing_export_v1_016A15_562508_EC0FC6` 与详细表；1 TiB/月免费扫描；已配全账户毛额 HKD 62 (~USD 8) 赠金预警 + 全账户净额 HKD 8 (~USD 1) 超支兜底 + 原 `clawock` HKD 8 告警 | **已接入（REST 优先，免装 700 MB SDK）**（`ops/host/google-benefits/gcp_cost_guard.py billing-summary / credits-summary / budgets`，默认 dry-run + 10 MiB 扫描上限） |
| **Google Cloud Storage (GCS) 美区加密异地灾备** | **已落地（Always Free $0/月）** | 项目 `clawock` 下已建单区域美区桶 `clawock-offsite-backup-us-central1`（`US-CENTRAL1`、`STANDARD`、统一存储桶级权限 UBLA、强制禁止公开访问 PAP、关闭版本控制、30 天 Lifecycle 自动删除）；本地先打包再经 OpenSSL AES-256-CBC + PBKDF2-SHA256 (600k iter) + Encrypt-then-MAC HMAC-SHA256 强加密后上传，绝不上传明文或凭据文件；30 天加密快照总占用远低于美区 5 GiB Always Free 上限（亚洲区无 Always Free，脚本 fail-closed 拒绝非美区） | **已接入每日定时备份**（`ops/host/google-benefits/gcs_encrypted_backup.py`，04:30 HKT，含端到端拉回解密还原校验；运维与恢复手册见 `ops/host/google-benefits/README.md`） |
| **Google AI Pro 1,000/月消费端 AI Credits** | 不可程序化当 API | 仅限 Antigravity / Flow / Gemini App 消费端超额使用，不能转作 Gemini / Vertex API 费用 | **不接** |
| **Google Search Console / Maps / Discovery Engine**（`clawock`） | 已有存量使用 | 已有 Maps API（Places/Static Maps/Routes/Maps Tools）与 Search Console，近 120 天毛费用均为 HKD 0.00 | **维持现状**（不新增付费调用） |
| **Google One 2TB/5TB 存储 / NotebookLM / Workspace Gemini** | 无适配 API | 无官方自动化 API 可安全接入 clawock ops 链路 | **不接** |

## 纯 Python REST 护栏工具（`ops/host/google-benefits/`）

为避免在 50 GB 小盘主机上常驻 ~700 MB 的 `google-cloud-sdk`，以下工具均通过 `_gcp_rest.py` 使用标准库 OAuth/REST 直接读取本机 ADC 凭据（也保留 `gcloud`/`bq` 可选回退）：

- **`gcp_cost_guard.py`**（纯只读）：
  - `billing-summary [--execute]`：查近 N 天毛费用、credits 抵扣与净费用（硬限 `maximum_bytes_billed = 10 MiB`）。
  - `credits-summary [--execute]`：按月与项目汇总 `UNNEST(credits)` 抵扣明细，并给出 Cloud Console 剩余余额核对链接（Cloud Billing API 不暴露剩余赠金余额字段）。
  - `budgets`：列举账单账户全部预算告警与 `creditTypesTreatment`（毛额 / 净额）。
  - `gcs-backup-dry-run <paths...>`：本地测算归档体积对照美区 5 GiB Always Free，不建桶、不写云端。
- **`gcs_encrypted_backup.py`**（美区 Always Free 客户端加密异地灾备）：
  - `init-key`：生成 `0600` 权限 256-bit 随机本地密钥（绝不打印密钥内容；需离线留存一份副本）。
  - `ensure-bucket [--execute]` / `verify-bucket`：校验并创建 `us-central1` 单区域 `STANDARD` 私有桶（强制 UBLA、PAP `enforced`、关闭 versioning、30 天 Delete 生命周期、零公开 IAM；fail-closed 拒绝亚洲区/多区域）。
  - `backup [--execute] [--notify-on-failure]`：默认 dry-run；带 `flock` 互斥锁与 `0700` 临时目录（失败不留脏状态），排除 `*.lock` 与所有凭据/密钥文件，打包并内嵌 `manifest.sha256` 后用 OpenSSL AES-256-CBC + PBKDF2-SHA256 + HMAC-SHA256 加密，核验 `Salted__` 头与 GCS 回执 `md5Hash`/字节数后写入本地 JSONL 台账。
  - `list` / `restore --dest <dir> [--compare-source]`：列举桶内快照与 5 GiB 占比，或从 GCS 拉回校验密文 SHA-256/HMAC 后解密、安全解包并逐文件核对 `manifest.sha256`（完整恢复步骤见 `ops/host/google-benefits/README.md`）。
- **`gemini_free_batch.py`**（零费用免费层）：
  - 先核实目标项目 `billingEnabled == false`（支持 `--transport auto|rest|gcloud`），再从同一项目读取 API key；仅配置环境变量 `GEMINI_API_KEY` 无法运行真实请求。
- **`vertex_public_batch.py`**（月度赠金公开内容批处理）：
  - 默认 dry-run（只输出 token 与最坏美元/港元估算），必须显式加 `--execute` 才会调用 `gen-lang-client-0373464573` 的 Vertex AI（`global/gemini-3.5-flash-lite`、`gemini-3.5-flash` 等）；支持 `--thinking-budget`（设为 `0` 可禁用 thinking tokens，避免思考模型在 `maxOutputTokens` 内静默截断正文），并透出 `finish_reason` 与分项 token 统计。
  - 执行前 fail-closed 核实项目绑定预期结算账户 `016A15-562508-EC0FC6`、拦截 `patrol` 调用、拦截私有路径与密钥样式文本、强制 `--max-usd`（默认 `$0.50`、硬顶 `$2.00`）与 `--max-output-tokens`，可选 `--ledger-out` 记录 JSONL 记账回执。
- **`weekly_en_recap.py`**（公开周复盘英文摘要低承诺试点）：
  - 严格只从 `origin/data-plane:memory/weekly/YYYY-WNN.md`（或经校验的非符号链接公开文件）读取已公开周复盘，绝不碰私有 `runtime/memory/`、账本或凭据。
  - 沿用默认 dry-run、结算账户校验、`--max-usd`（默认 `$0.10`、硬顶 `$2.00`）与 `gemini-3.5-flash` + `--thinking-budget 0`；内置 `source_sha256` 幂等跳过与质量闸（校验 `finishReason=STOP`、4 节结构、零中文/LaTeX/寒暄泄漏与标的代码覆盖），原子落盘 Jekyll 兼容草稿至 `logs/weekly-en-drafts/<week>.en.md` 并写 `spend-ledger.jsonl`，不影响现有中文站，默认不启用定时任务（按需手动运行，运维用法见 `ops/host/google-benefits/README.md`）。

## 预算告警与防打穿配置（`016A15-562508-EC0FC6`）

| 预算告警名称 | 覆盖范围 | 统计口径 | 月度阈值 | 触发档位 |
| --- | --- | --- | --- | --- |
| `billing-account monthly credits gross guard (HKD 62 ~ USD 8)` | 全账户所有项目（含 `clawock` + `gen-lang-client-0373464573`） | `EXCLUDE_ALL_CREDITS`（毛消耗，盯赠金燃烧） | **HKD 62**（~USD 8，留 ~20% 缓冲） | 25% / 50% / 80% / 100% 实际 + 100% 预测 |
| `billing-account net out-of-pocket guard (HKD 8 ~ USD 1)` | 全账户所有项目 | `INCLUDE_ALL_CREDITS`（净实付，防扣现兜底） | **HKD 8**（~USD 1） | 50% / 80% / 100% 实际 + 100% 预测 |
| `clawock HKD 8 (~USD 1) alert`（原有保留） | 仅 `clawock` | `INCLUDE_ALL_CREDITS` | **HKD 8** | 50% / 80% / 100% 实际 |

> 说明：GCP 没有原生「赠金归零自动断流」硬开关，需依靠上述毛额+净额双层预算告警 + 本地 `--max-usd` 单次硬上限 + 定期 `gcp_cost_guard.py credits-summary --execute` 记账复核共同防打穿。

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
