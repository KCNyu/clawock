# 共享规范：intraday 状态横幅 sidecar（hk + us Mode 7 共用，单一来源）

> 抽出来避免 hk/us 两个 SKILL 各写一份导致 drift（2026-05-31）。调用方是共享的 Mode 7 正文
> `skills/_shared/intraday-mode7.md` 第 4 步；盘中 cron 第一轮就读本文件，规范以本文件为准。

`build_dashboard` 读它刷新 dashboard **顶部状态横幅** + **Today's Movers 每条归因**（缺失/解析失败容错，横幅自动隐藏；非关键，漏写不影响 WeChat 报告投递）。**只填下面 `status_banner` 与 `movers` 两个字段的文本，不写其他字段。**

写 Step 1 回执的 `sidecar_path`，文件名为本档 HKT 日期的 `intraday-insights-{YYYY-MM-DD}.json`。
```json
{
  "status_banner": "一句话 ≤160字：regime + 今日盈亏主来源 + 最该盯的一件事（盯盘提醒口吻）",
  "movers": {"代码": "一行归因 ≤120字：催化 / 板块beta / 纯杠杆放大噪音 + 操作含义(追/不追/观望)"}
}
```
- **模型只写 `status_banner` / `movers` 文本**；`generated_at` 由 postflight harness
  以当前真实 UTC 写入，禁止模型生成或猜测基础设施时间。
- 横幅写**本档新变化**及下一触发点；`delivery_mode=no_change` 不改写 sidecar，
  不能把上一档的判断盖上新时间。超过 160/120 字时 harness 与发布侧按同一契约截断；字段类型错误时拒收 sidecar，
  盘中微信仍正常投递。
- `movers` 覆盖 context 里 `anomalies` / today_movers 的**每个**票；**杠杆 ETF 要点明"杠杆放大"、区分标的真涨还是纯 beta**。
- **催化优先引 `context.mover_news`**：该票有 `signal=interrupt` 的条目就用它的已证实的消息写归因，时间影响判断时再引用；`halts` 命中先写停牌；`found` / `no_recent_filing` / `index_fund_no_issuer` / `degraded` 各自照实说（分别是「有窗口内公告」「无一手公告」「指数基金无发行人」「催化源未取到」）。
- **数字、价位和来源使用 Mode 7 第 2 步的字段引用**；归因未证实就说还分不清个股消息和板块带动，**不编造财报/新闻**。
- SPCH 按无限子弹流处理；不在横幅或归因里重复一般止损/减仓提示。
- postflight 校验后把本代草稿归一化到供 dashboard 读取的 per-date 文件。当前在盘市场的下一份有效 sidecar 更新横幅。
