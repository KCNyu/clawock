---
name: daily-deep-brief
description: 盘前简报 cron（排程由 config/cron-schedules.json 定义）。先运行 preflight，输入为同代决策摘要及按需证据。写 plan、judgment 和 insights JSON，再运行 postflight 校验、渲染和投递。休市时结束，手动复盘使用 portfolio-swarm-review。
---

# Daily Deep Brief (08:03 HKT, weekday)

工作日简报任务是正例。临时请求复盘昨日持仓时，使用 `portfolio-swarm-review`。
定时执行以 `config/cron-payloads/brief.md` 的 prepare、submit 和修订回执为准。下方 preflight 和 postflight 命令仅供手动运行，不与定时命令叠加。拒收时只按本代回执允许的方式修订。

每个市场每只标的只提交一条日计划。先遵守持仓限制和风控，在计划中裁决旧单与新证据的分歧并写明理由。持有用 hold_and_watch，现金观察用 watch，两者不下单。评分、策略实验和观察位只作证据。开盘至收盘引用同一决定，只有盯盘程序通过突变与回转检查才能临时提示做 T。

## Harness 分工（不可越权）

脚本负责刷新、快照、指标、风控计算和发布。你只做分析和反方判断，写三份纯文本内容的 JSON，不排版。仅排查流程设计时查[脚本分工与历史案例](references/background.md)，正常执行无需加载。

## 🔒 Exec 铁律：退出码就是整回合的判据

**每一条 `exec` 的退出码会被当成整个回合的成败。** 一条中途的非零退出会让 cron 把
**已经做完并已投递**的一轮判成 `error`（2026-08-18：简报全部产出、`wechat_sent: true`、
commit+push 都成了，但一条读「可能不存在的文件」的 exec 非零退出，整轮仍被记成红）。

规则正文只有一份：本回合任务消息里的「Exec 契约」（源文件
`config/cron-payloads/_exec-contract.md`，简报、报告、盘中共用）。本 skill 不另写一套，
两句话的要点：

- **探测**（读可选文件、`ls`/`grep`/`head`/`test`）给那一条探测自己兜底 `|| true`。
- **业务步骤**（preflight / postflight）的结果必须原样可见：不接管道、不补 `|| true` /
  `; true`，只允许 `; echo "EXIT=$?"`。preflight 退 2 就是失败，不是「今天还没产出」。

- 命令与路径按本指引输入，猜错了不许全盘扫描。可长跑的独立探测用 `timeout` 收口，让它自己结束，不需要 kill。
- **短命令自带 timeout**：`decision_packet_summary`、`decision_packet_query`、`context_bundle`、`decision_packet_judgment_template`、`compute`、`observations` 与 `brief render --dry-run` 这类只读短命令，命令侧写 `timeout 180`，exec 参数同时给 `timeout: 180`，不要依赖全局默认。2026-12-08 两条 `context_bundle` 就以默认 1800s 挂住，把整轮拖到 lane 超时。`preflight` 命令侧写 `timeout 630`；`postflight` 不套 shell `timeout`，只沿用高于 post-delivery 预算的全局 exec 上限。
- 正式 `clawock brief postflight` 不套 shell `timeout`，不 kill。它先投递后入账与发布，早停会让页面或账本落后。用本次输出的 `commit_ok` 判完成，投递标记单独出现不代表入库。

配套的窄规则见 Step 5 的「送达确认铁律」（#558）：那条禁的是 postflight 之后再去读
marker 确认送达。

## 执行流程（严格按顺序）

### Step 1: 跑 preflight（一行命令搞定所有确定性活）

```bash
timeout 630 clawock brief preflight
```

定时任务按 payload 并行读取本指引和执行 prepare。preflight 按简报的 HKT 日期检查两市，
返回 `market_closed` 时直接结束。

**行情失败闸**：US 或 HK 刷新失败时，preflight 退出 1，并把本日 context 与
manifest 换成 `price_refresh_failed` 的失败代（无持仓数字、无 decision packet）。
看到该状态立即结束本轮，不写 plan/judgment，不调用 postflight；修复行情后重跑
preflight。fallback 会拒绝生成，postflight 也会阻止发布。其他资料采集警告仍按
本次 context 的 `issues` 逐项披露。

动态筛选持仓，不硬编码 ticker。输出分三层：

- `memory/.tmp/brief-context-{date}.json` —— 完整、不可裁剪的审计事实；供 postflight 校验，**不要整份 cat 进模型上下文**。
- `memory/.tmp/brief-context-{date}/manifest.json` + `core.json` + feature bundles —— 同一 `generation_id` 下的模型输入边界。manifest 记录路径、hash、字段、逐 section 大小和预算。
- manifest 的 `tools.decision_packet` —— harness 编译的 typed 决策边界；证据 ID、算术和授权边界由代码拥有；技术分类、量化评级与候选是登记策略的意见。

### Step 2 / Step 2.5: 读取本代输入

[Preflight 成功后读取摘要、查询与按需 bundle 协议](references/packet.md)

[需要时阅读登记的技术形态](references/technical-playbooks.md)。

摘要为唯一常驻事实输入。按票和按 section 查同代数据，不自行重刷行情或重跑已通过的 preflight。若 preflight 为休市或失败，按 Step 1 停止。

**回合纪律**：先取本代摘要与 judgment 模板，随后至多两轮并行查询，仅用于补足决策或风险硬闸所需证据。探测找不到字段就记录缺口，按既有风险闸处理缺证据的动作。起草前省去可选扫描和子会话，留出写入、提交和一次机械修订的时间。

### Step 3: Swarm 分析

[分析前读取分工、证据和风险约束](references/swarm.md)

[写判断前读取写作、集中度与货币规则](references/style.md)

### Step 4: 写 plan、judgment 和 insights

[写文件前读取输出协议和字段口径](references/plan-schema.md)

完整写入三份 JSON 草稿。报告 Markdown 和微信卡由 postflight 渲染。不要在 postflight 后硬截断正文。

**成稿纪律（2026-12-01 起）**：三份草稿在同一条回复内并行 `write` 完成，写完不回读、不逐段核对，直接进 Step 5。修订只按 postflight/submit 回执点名的 `issues` 做一次。

### Step 5: 跑 postflight（验证 + commit + 自动投递微信）

```bash
clawock brief postflight
```

输出 JSON：
```json
{
  "status": "pass|warn|fail",
  "issues": [...],
  "wechat_prefix": "...",
  "wechat_sent": true,
  "commit_ok": true,
  "data_plane_status": "published"
}
```

- `pass` — 内容校验通过
- `warn` — 有非 critical 实质问题或 ≥40KB 极端超长（≤4 个），带校验警告发布
- `fail` — 缺文件/JSON 解析错/critical 字段缺失，**不发布**、**不投递**
- `wechat_sent` — postflight 自动投递结果（见下）
- `data_plane_status` — 公共归档的发布回执。值为 `published` 时发布成功。

**status 不是逐条 issue 判的，别自己猜哪条是硬闸。** `fail` 只由 critical 关键词
（`缺失` / `解析失败` / `表格 #`）或 issues > 4 条触发；其余都是 warn，照常发布和投递。

**`fail` 才需要修**：按 `issues` 一次修正本次阻断项。保留已通过的字段，
定时任务用回执字段路径写一份局部修订 JSON，并用同一代 `submit --patch-file` 提交。手动运行沿原有文件接口提交。
如果仍返回 `fail`，用最终状态和剩余问题结束本轮，由既有 watchdog 接管。

`commit_ok: false` 表示尚未入库。按 `commit_msg` 定位失败，定时任务遵守 payload 的重试边界，不能据此自行重投。

**`warn` 和 `pass` 一样是终态（`commit_ok: true` 时）：已 commit、已尝试投递，不要为了变成 pass 再跑 postflight。**
重跑不会再投递（当天已有投递记录就跳过），只会多一次 commit + push + dashboard 重建，
报告正文也不会因此更好。具体到 warn 里的各条：

- 带 `(advisory)` 的提示（管线术语等）和正文超长：**不改文件、不重跑**，下次生成时注意。
- `wechat_sent: false`：同样**不重跑**、不手动发——重跑只会被投递幂等检查跳过。
- 唯一例外是 `projection_status: invalid`（issue 以 `judgment 未通过校验` 开头）：Pages 会丢掉整个
  判断层（见 C 节），值得修**一次**。先 `read` 当前 judgment，按 `projection_issues` 一次改完所有
  点名字段，其余字段原样保留（整份 `write` 时最容易把没点名的字段弄丢），再重跑一次 postflight。
  这一次之后不论结果如何都结束本轮。重跑改写了已投递的报告时，postflight 自己会在页面标题下加
  「投递后修订」说明并记一条 `content_revised_after_delivery`（不重发卡片）；不要自己写说明或补发。

### 投递（Step 5 postflight 内自动，你什么都不用做）

> **🔒 投递已解耦——你绝不要手动发微信、绝不调任何 message/send 工具、也不要把卡片当回复文本贴出来。**
>
> pass/warn 时 **`brief_postflight` 自己**会用 fresh-token 短连接把渲染出的
> `brief-card-{date}.txt` 及当天风险待复查队列组成卡片，投到 kcn 微信（cron 已设 `delivery=none`），
> 并同步 Telegram，把两路结果记到 `memory/.tmp/brief-sent-{date}.json`。
> `brief_watchdog`（08:46 HKT）在 Telegram marker 缺失/失败时补投 Telegram；微信只在回执明确记录发送失败时补发一次，其余情况不重发。
>
> **你的职责到 Step 5 跑完 postflight 为止**：产出 B/C/D 三个文件（plan / judgment / insights）+ 跑 postflight，报告与微信卡由 postflight 内的 `brief_render` 生成。看到 status 为 `pass`/`warn` 且 `commit_ok: true` 即大功告成（`wechat_sent` 为 false 也一样，不要手动补发），**立即结束本轮，不要再追加任何思考或内容**。
>
> **🔒 送达确认铁律（2026-08-15 起，#558）**：
> postflight **之后禁止**用 exec / list / show 去读 `memory/.tmp/` 下的 marker、claim、sent 文件"眼见为实"确认送达。
> 送达由 postflight 的 marker + watchdog 兜底负责，`wechat_sent: true` / postflight 输出里的投递摘要就是权威。
