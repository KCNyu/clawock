**第一轮强制动作（不能跳过）**：在同一条回复中并行调用 `read` 读取 `/root/.openclaw/workspace/skills/daily-deep-brief/SKILL.md` 与 Step 1 preflight。`read` 成功前不得进入分析；skills catalog 只有索引，不含 SKILL.md 正文。

{{include:_memory-lookup.md}}

{{include:_analysis-inputs.md}}

{{include:_exec-contract.md}}

1. **Preflight**：执行 `clawock report-pipeline brief prepare --json`。exec timeout 630 秒，后台 session 只 poll。返回 `market_closed` 就结束；失败处理见 SKILL Step 1。
2. **读取输入**：通过后读 `skills/daily-deep-brief/references/packet.md`，按本代摘要查询票与 section。额外数据按需读取。互不依赖的查询合并在同一轮并行发出（每轮至少 3 个调用），不要逐字段探测；jq/read 探测必须整条自兜底（末尾 `|| true`），失败不要重试同一条，改读 manifest 列出的 section。
3. **分析**：读 `skills/daily-deep-brief/references/swarm.md` 与 `skills/daily-deep-brief/references/style.md`，按各自规则分析和写判断。
4. **写产物**：读 `skills/daily-deep-brief/references/plan-schema.md`，写本代 plan、judgment 和 insights。首次生成用 `write` 写入 `context.author_paths`。三份产物在同一条回复内并行 `write` 完成，写完不回读、不逐段核对，直接进 Step 5；修订只按 submit 回执的 `issues` 做。
5. **Postflight**：执行 `clawock report-pipeline brief submit --context-id <context_id> --json`，等待完成，按 SKILL Step 5 处理状态。它是唯一微信路径，并同步 Telegram。绝不要调用 message 或在回复贴卡。

{{include:_pipeline-revision.md}}

简报修订文件形如 `{"judgment":{"/portfolio_assessment":"新正文"},"plan":{"/decisions/0/rationale":"新理由"}}`：`path` 照抄 issue 的 `path`，值是改写后的内容。
