**第一轮强制动作（不能跳过）**：在同一条回复中并行调用 `read` 读取 `/root/.openclaw/workspace/skills/daily-deep-brief/SKILL.md` 与 Step 1 preflight。`read` 成功前不得进入分析；skills catalog 只有索引，不含 SKILL.md 正文。

{{include:_memory-lookup.md}}

{{include:_analysis-inputs.md}}

{{include:_exec-contract.md}}

1. **Preflight**：执行 `clawock report-pipeline brief prepare --json`。exec 参数为 `timeout: 630`、`yieldMs: 120000`，仅在返回 `Command still running` 时用 `process` poll 同一 session。返回 `market_closed` 就结束；失败处理见 SKILL Step 1。
2. **读取输入**：按 `skills/daily-deep-brief/references/packet.md` 先取本代摘要与 judgment 模板，然后至多两轮并行查询（只补决策或风险硬闸缺口）。省去可选扫描和子会话。达到上限就写出缺口，以已有同代证据完成草稿；证据不足的动作按硬闸处理。引用风险分散比率时，先核 `/ctx/risk_metrics/correlation/diversification_ratio`。
3. **分析**：读 `skills/daily-deep-brief/references/swarm.md` 与 `skills/daily-deep-brief/references/style.md`，按各自规则分析和写判断。
4. **写产物**：读 `skills/daily-deep-brief/references/plan-schema.md`，写本代 plan、judgment 和 insights。首次生成用 `write` 写入 `context.author_paths`。三份产物在同一条回复内并行 `write` 完成，写完不回读、不逐段核对，直接进 Step 5；修订只按 submit 回执的 `issues` 做。
5. **Postflight**：执行 `clawock report-pipeline brief submit --context-id <context_id> --json`，等待完成，按 SKILL Step 5 处理状态。它是唯一微信路径，并同步 Telegram。绝不要调用 message 或在回复贴卡。

{{include:_pipeline-revision.md}}

简报修订文件形如 `{"judgment":{"/portfolio_assessment":"新正文"},"plan":{"/decisions/0/rationale":"新理由"}}`：`path` 照抄 issue 的 `path`，值是改写后的内容。
