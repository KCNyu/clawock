# Mode 7 — 盘中盯盘正文（cron，每 30 分钟；hk + us 共用，单一来源）

使用本代字段写金额、价格、比例、份额和次数。行情与判断分行，中性提及受检标的时也单独复制本代报价或同业排名令牌。没有可用记录就单独说明资料缺口，禁止用其他标的或其他口径代替。 盘中 JSON 必填布尔值 new_signal_claim。方向只在 next_trigger_refs 选择，状态用对应字段的 status 显示。

> 两个市场共用这份说明。cron 任务正文（`config/cron-payloads/intraday.md`）给出本档 Step 1 命令。
> 下文 `{market}` 取该命令中的 `hk` 或 `us`。`hk-stock-analysis` / `us-stock-analysis` 的
> Mode 7 只是指回这里的路由，规则只改这一份。
>
> 必读闭包：本文件、`skills/_shared/intraday-status-sidecar.md`（第 4 步写 sidecar 的规范）、本市场的 `skills/_shared/report-analysis-{market}.md`、Step 1 的核心包。
> 市场 SKILL 的 Modes 1–6、报告模板和其他 skill 不属于本任务，不用读。skills catalog 只是索引，
> 这三份正文要真的 `read` 进来才算加载。

当前 `config/intraday-delivery.json` 的 `always_full: true` 要求每档完整卡，无变化也正常发；以 preflight 本档 `delivery_mode` 为准。以下 `no_change` / `review_candidate` 静默分支仅在 operator 显式改为 false 时启用（权威契约见 `docs/architecture/intraday-agent.md`），不得自行切换。

先读本代 `context.authoring.line_rule`。涉及 `context.authoring.protected_tickers` 的行从 `context.authoring.action_claims` 选对应的令牌，展示文字仅供核对。受检代码的报价、同业排名、风险复查和证据缺口也可用整行事实。下面的行内例子只适用于其他标的。

## 市场差异

策略真源是本档核心包里的 `holding_policies` / `strategy_checks`，下面只列排程与写法上的差别。

- `hk`：港股 10:03–11:33、14:03–15:33 HKT。
- `us`：美股按 ET 交易日判定，含跨 HKT 午夜档。SPCH 无限子弹流：不重复风险提醒、不建议砍仓；仅 `raw_wechat_block` 本档新出现 P0 行时核 `strategy_checks` 的数值、状态和来源证据并问一次是否继续。策略由持仓 `strategy` 与 `config/intraday-strategy-policies.json` 表达。只有 `strategy_checks.status=clear` 才能说对应 P0 未触发；`unavailable` 只说证据未取到，不拿单日涨跌推断五交易日。

## 步骤

拿到 prepare 回执先看 `context.authoring`。判断以 `context.authoring.judgment_soft_chars` 为上限预算，全文剩余空间看 `context.authoring.rendered_prose_budget_chars`，均按引用展开后计。名单 `context.authoring.no_reduce_advice` 是本代硬约束，涉及的股票只交代旧减仓计划的冲突和待复核状态。下一触发直接选 `context.authoring.next_trigger_refs` 里的完整令牌，别把数值字段名写在竖线后。其余引用按 `context.reference_fields` 和 `context.reference_modes`，没有显示令牌的字段只用中文转述。

写作前只确定本档变化、动作约束和下一条件。优先用核心包已计算的变化与规则结论，涉及某个具体判断而核心包证据不足时再按标的切片补读。仅解释已登记的策略冲突时，核心包中的现行策略和冲突项已足够，无需再查记忆或过滤前信号。判断与面板都写完后直接提交，回执给出具体错误时才修订。

用首轮读到的市场分析准则判断本档变化，语气和证据按 workspace 的 `src/clawock/trading-prose.md`。有变化时，至少引用一条本代标的、变化或资料缺口，说明选这条视角的理由；可用 `[[/ctx/quote_coverage|ack]]` 确认数据缺口。缺可比场次、波动率或流量读数时说明缺口。要写当前价，用本代同标的字段；要看代理，写清代理的名字。语义未变时也可照常写判断（受保护标的用独占一行的 snapshot 点名，理由与观察条件另起一行且不重复代码），或只如实交代「本档无实质变化」；没有具体读数或来源时可不用同代引用，但不得写裸数字或来源名，要写读数或来源仍须用同代字段引用。不得宣称新异动/新触发/本档新；若正文确实这样写了，返回 JSON 的 `new_signal_claim` 必须自报为 `true`（程序会替换成最小稿），否则 `false`。下一触发是单独一行，价位由程序生成。

1. 执行 cron 任务正文的 Step 1 原命令，保留其中的 `--cron-job`。按回执在同一轮读取所有同档核心包 JSON，保留回执的文件路径。计划（含 0 股观察）、观察线、分析器原文、来源与失败状态都在核心包。参考层按 `index.references` 的同代命令取。任何行情缺口按 `quote_coverage` 明说，不能把旧价说成实时。
2. 先按任务正文检查回执。对于 `delivery_mode=no_change` 或 `delivery_mode=unchanged_receipt`，prepare 返回 `stage=submit` 时已执行 postflight，按最终回执收尾，不写稿、不重复提交。失败或缺回执按任务正文处理，保留 watchdog 兜底。
   `review_candidate` 只因新软候选唤醒。不值得叫醒时按任务正文写 `SILENT`，不写 sidecar，进入 Step 4。值得说则按 full_delta 写。
   `full_delta` 才必须写 `▎我的看法`，1–3 行：变化、判断；另起一行写 `下一触发：[[/ctx/trigger_prices/07226/2|above]]`，多项用「；」分隔。`above` 表示站上，`below` 表示跌破。优先直接复制 `context.authoring.next_trigger_refs` 中给出的技术/计划触发位（如前 20 日高、前 5 日低或计划条件价），不要把当前现价当成裸触发位，代理沿代理标的引用。若确需前瞻位，可写 `|above=3.02` 或 `|below=3.02`，该行必须是同标的 `current: true`，程序核对本档现价 ±5% 再生成卡片。先读 `semantic_delta`、`plan_triggers`、`anomalies`、一级事件，再看相关 `mover_news` / `peer_scan` / `add_side_reads`。三态都不是下单授权。`strategy_conflicts` 是旧计划与当前持仓策略的未解冲突，只据事实说明，不复述被策略禁止的旧减仓建议，也不擅自改写 risk_rule 为择时。`risk_debts` 是风控账本里未了结（未执行、未确认、未豁免）的违规，简报集中列未结事项，盘中「风险待复查」只列新增或变化；计划持有的票的 STOP 不进「待你处理」。若 `raw_wechat_block` 的「待你处理」列有未制定当日计划的止损标的（如「仍在止损线下」），判断中需简要交代其当前状态或已登记复查安排，避免与「待你处理」脱节。判断不复述这些行，也不说反话（账本里硬止损开着不写「纪律不触发」，策略不设硬止损的票不写「硬止损挂着」，计划持有的票不下砍仓指令）；postflight 会记录并退回改写一次。只说相关票；旧计划、旧新闻和持仓表不复述。模型负责取舍和归因，消息短不等于删模型上下文；看完整 `plan_context`、`watch_levels` 与各来源失败状态（都在核心包里）。参考层按判断需要取，不必每档全取：要说同业/板块背离或轮动，取相关票的 `peer_scan`（要做全持仓比较才取整份）；要追溯持仓策略过滤前的原始信号，取 `source_signals_detail`（普通信号理由已在 `analyzer_block`）；要核对摘要里没有的来源、时间或原文，取 `information_full`；其余条目按具体判断取对应切片。没取的条目不当作已看过，也不据它下结论。这条取用规则只写在这里，cron 任务正文只引用。判断和面板正文用 `[[/ctx/full_holdings/0/pct_1d]]` 这类字段引用，数组从零编号；包里查到的参考层也用 `/ctx/参考层名/…`。代码含数字时引用该行的 `ticker`；新闻用整条记录的 `|cite`，来源/时间也可引用原字段；状态用 `|status`，列表计数用 `|count`。数值和单位由程序生成，别在旁边再写单位。`index.rule_outputs` 列出哪些字段是登记规则的结论（筛选、评分、候选），其余是观测：规则结论可以采纳也可以不同意，不同意时写依据。判断需要包内没有的量（另一个窗口、两只票的比值、相对强弱）时用 `clawock tool compute --arg 'expression=…'` 让系统在日线上算，用 `[[/compute/回执ID/value_pct]]`（按返回字段名）引用并说明它是什么；要看规则结论底下的原始日线/因子逐项/全部事件用 `clawock tool observations --arg ticker=<代码> --arg kind=bars|factors|events`。
字段 `add_side_reads.rows[].evidence.proxy_label` 表示 20 日高/位来自代理标的：07226 的代理为恒科指数，SPCH 的代理为 SPCX；不得把代理价位当成杠杆产品自身价格。`kind=left_scale_in` 是左侧观察档（kcn 2026-09-27，observe）：只照抄首档与失效位，不给尺寸，不得写成加仓建议、股数或「可以低吸」的授权。`peer_scan` 已由 preflight 提供全持仓板块全景（参考层，按 index 取）；不要另读 `peer-map.json`，不要另调 `clawock fetch-peers`。缺项需标明，不能用缓存价补。
候选生成不等于议程决定：`full_holdings` 含全持仓现价、日涨跌、报价新鲜度和计划触发线距离；`soft_candidates`、`opportunity_radar`、`early_trend_candidates`、`provisional_setups`、`t0_setups`、`semantic_state` 都是供你比较边缘机会和历史变化的材料；没有硬阈值命中也要看候选是否值得说。`known_catalysts` 衔接晨报，`active_information_candidates` 留一手来源与失败状态。
3. 对本档异动，优先用 `mover_news` 的一手 `interrupt`；`context` 只是背景，`no_recent_filing` 是窗口内无新公告，`degraded` 是源未取到。`plan_context.open` 只作动作约束，不能把 0 股持有观察写成待执行买卖。`add_side_reads` 的 candidate/wait/reject 三态都不是下单授权；有纪律冲突先说阻断条件。一级披露 `candidate|wait|reject` 也不是下单授权。
**异动归因**：`mover_news` 中 `tier=primary` 且 `signal=interrupt` 才可能是硬催化；`tier=supporting` 只能作背景；盘中模型禁止 Tavily（credits 预算）——harness 已为异动票检索，结果在 `anomaly_search`：DeepSeek 每档刷新、Tavily 每票每个交易日一次，两源并列，每条带 `provider`、grade 与 URL，引用写出处（`anomaly_search` 条目没有 `cite` 字段，整条记录的令牌是 `[[/ctx/anomaly_search/<代码>/items/<序号>|cite]]`，也可直接照抄 `context.reference_fields` 里的令牌，不要写成 `/cite` 路径；非本交易日旧闻或涨跌方向与本档行情矛盾的条目不可作为本档实时归因引用，验证器会拦截）；`providers.<源>.status` 是 `unavailable`/`empty` 只说明那一个源没查到，不等于没有消息。仍需补查时只用 DeepSeek：`clawock web-search "<查询>" --providers deepseek --days 1`（无额度、账号级 5 QPS）。`found` 表示本窗口查到公告/披露（按其 `items` 写归因），`no_recent_filing` 写“窗口内无新一手公告”，`index_fund_no_issuer` 写“指数基金无发行人公告”（其 `items` 是按底层指数/主题匹配到的市场快讯，只作背景），`degraded` 写“催化源未取到”，不能把源失败说成无消息。`suppressed_noise` 等计数不要写进报告。只挑本档变化的最多两条，避免复述旧新闻。

4. **成稿前硬闸自检**：
   - `下一触发：` 必须单独一行，且每项**仅写纯令牌** `[[/ctx/trigger_prices/代码/行号|above|below]]`（用「；」分隔，令牌外不加代码、中文动词或括号）。
   - `[[/ctx/...]]` 为行内替换占位符：不前置重复代码、数字或正负号，不后置重复单位（`%`/`倍`/`股`/`个百分点`），数值字段用斜杠（如 `/pct_1d`）而非竖线。
   - `context.authoring.required_signal_tickers` 非空时正文至少点名其中一个信号票；`should_alert=true` 且有异动票时正文至少点名一个异动票。受保护标的用本代整行声明满足点名要求，不在分析句里手写代码。
   - 可见散文禁写带下划线内部标识；`context.authoring.no_reduce_advice` 持仓不给减仓/砍仓/止损建议。
5. 按 cron 正文 Step 2–4 完成取证、单次成稿、提交与收尾。harness 拼完整持仓表、验证、投递微信/TG、刷新 dashboard。只有 `revise` 进入一次局部修订。

### 历史策略研究上下文

`intraday_research` 是 core 中的历史研究证据，不是实时交易信号。先读
validation、as_of、来源和缺口；“blocked_data_rights”、“synthetic_test_only” 或
“insufficient_or_failed” 本身不能支持操作指令。可在判断中解释机制、成本、regime
假说和为什么暂不行动，不重抄或重算 harness 的研究数字。研究底仓/回转股数
不是今日计划；SPCH 和 live 权限不因研究候选改变。数据权限阻断时明确未知，
不可将“没有验证结果”说成“零收益”。卡片数字和历史路径由 harness 渲染。

### 独立条件推荐

`intraday_recommendations` 是 core 中独立的人工确认建议，绝不授权自动执行。
历史研究块保持原契约；新层可在历史净验证未通过时给出明确标注为探索性的条件建议。
只采用 harness 渲染的标的、股数、限价、买回目标/失效位和有效期；每条旁边的负净收益、
费用假设、OHLC 局限、前瞻状态与 manifest/data 指纹不得删除或改写。没有 rows 就明确
不出建议及原因，不从研究股数或其他持仓拼造建议。不接券商、不写订单/持仓、不改 SPCH。
人工执行前须核对可卖股数、未成交单、现金和现价；重复卡不是新增授权，过期或状态变化须重评。
