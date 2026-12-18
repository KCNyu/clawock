# 开盘、午盘和收盘报告的正文

先用本市场的分析准则看行情，再写给 kcn。先交代能核对的事，接着说它让你怎么看仓位。每段讲一件事。prepare 回执的 `context.authoring.rendered_prose_budget_chars` 是引用展开后的正文可用字数，固定标题和卡片已扣除。给新闻标题和数值展开留空间，保留必需证据与判断，已有表格数据不逐行重报。软上限用作写作预算，无最低字数目标。手写报告没有 prepare 回执时，长度由你自己判断。

成稿前先看 `context.authoring.no_reduce_advice`。名单里的每只票严格禁止给减仓、砍仓或止损建议，旧减仓计划只写与现行策略冲突并待复核。已登记的策略和复查状态直接用本代资料，只有影响本档判断且本代缺失的证据才另查。

先读本代 `context.authoring.line_rule`。涉及 `context.authoring.protected_tickers` 的行从 `context.authoring.action_claims` 选对应的令牌，展示文字仅供核对。受检代码的报价、同业排名、风险复查和证据缺口也可用整行事实。下面的行内例子只适用于其他标的。

## 正文三段

- **▎情绪面**。先处理停牌、异动和逐票资讯，再讲市场和同业背景。本节保留板块全景。按 `peer_scan` 的 `top_3` 引用有报价的前三名，交代持仓在同业中的位置（`rank` / `rank_size`），再用一句解释背后的市场情绪。当天走势和五日表现有分歧时，对照 `pct_1d` 与 `pct_5d`。杠杆腿按 `anchor_ticker` 报原股或指数代理的位置，腿本身不占名次；跨市场对照带上原股的场次，缺同场数据就说明缺口。篇幅紧时先删逐票旧闻细节，再减每票消息条数，全景至少保留前三、位置与一句归因。
- **▎技术面**。用 `signal_count` 和信号明细定位影响时机的价格行为。有未刷新行情时按 `quote_coverage` 点名，旧价标明场次，只作背景。平静的一档可以说明在等什么。
- **▎操作建议**。先用 `plan_context` 做计划对账。未取到计划就明说未对账，核实计划为空后才说没有未成交决策。纪律动作（`driven_by=risk_rule`）保持已登记的条件和 MOO 等委托方式。要改计划，交代新事实和理由。计划持有、止损豁免、未结风险照各自记录写；用户已经撤销的单按已结案写，候选去向只列为观察。股数和触发位已在「📋 未成交计划」或行情表，不在散文重复报。
- 本档要求风险段时，加 **▎风险提示**。告诉读者现在哪项敞口或红线值得留意，状态照风险账本。装配器负责标题、行情、计划和表格。

## 异动与实时消息都放在情绪面

1. 按 `mover_news.halts` 先交代停牌，说明已知原因与复牌时间；时点未公布就写未知。逐一交代 `anomalies` 的票，同向且共用证据的可以合写。用 `mover_news` 核对出处和时点，`tier=primary` 且 `signal=interrupt` 才有资格作硬催化，`tier=supporting` 作为背景。即使有公告，也要说明它怎样解释这次异动。
2. `no_recent_filing` 时先看 `known_catalysts`。本窗口没新公告而已知消息仍可能相关时，说清两件事；没依据就先保留归因。`index_fund_no_issuer` 看指数成分与板块，`degraded` 要点名哪项资料没取到。`mover_thesis` 有 `triggered` 或 `watch` 红线时，顺带说一句它跟异动的关系。操作许可照计划和风控记录，catalyst 评级只是登记策略意见。
3. 逐票查 `live_information.summary`。有当前资讯或只确定了提交日期的公告时，每只相关票至少引一条，优先当前公告。在情绪面逐一使用回执 `context.news_cites` 所列各票的完整令牌，或引用同票的原记录。保留时间、出处和新旧标签；引用标记为 `inherited_from` 的新闻时明确原股或指数才是消息主体。各源分别核 `live_information.degraded`，说明哪个没取到。旧闻、单条媒体报道和传闻按各自置信度写，单一来源要署名。
4. 证据紧挨它所支持的那句判断。把 `source_class` 翻成读者熟悉的说法，`exchange_filing` 是交易所公告，`hkexnews_filing` 是港交所公告，`sec_filing`、`sec_filing_mirror`、`sec_fulltext` 是 SEC 文件，`finnhub_filing` 是公司公告（Finnhub），`market_flash` 是市场快讯。异动归因与证据留在原小节内。

## 数值和引用

程序给出价格、涨跌、盈亏、占比、集中度、因子值、排名、触发位、日期差、相关性、回撤、β/Vol、回执和计数。你选因子，解读情绪和消息，说明归因、反方、证伪条件、信心和动作。情绪里的数字一样照程序字段填。读者只看得到这条微信，用交易语言讲判断，内部标识只写在引用的路径里。

- **行内替换占位符（不是脚注）**：`[[/ctx/...]]` 会由程序原位展开为实际代码、数值和单位。**严禁**在令牌前重复手写代码、数字或正负号，也**严禁**在令牌后重复写 `%`/`倍`/`股`/`个百分点`（错写 `00100[[/ctx/anomalies/0/ticker]]` 会展开成 `0010000100` 导致校验失败，正确写法是直接写 `[[/ctx/anomalies/0/ticker]]`；错写 `+9.59%[[/ctx/holdings/00100/today_change_pct]]` 会变成 `+9.59%9.59%`，正确写法是直接写 `[[/ctx/holdings/00100/today_change_pct]]`）。
- 数值引用叶字段，在需要显示数值的地方写 `[[/ctx/holdings/00100/today_change_pct]]`；数值字段名用斜杠（如 `/top_3/0/pct_1d`），不要写成 `|pct_1d`。程序带出单位。日期、场次和标的代码同样来自本代，数字代码引用 `ticker` 字段。
- 新闻引用记录本身，例如 `[[/ctx/live_information/summary/00100/0|cite]]`。数组从零编号。按回执 `reference_fields` 的类型、允许的显示令牌和完整 `token` 引用；未单列字段按 `reference_modes`。空字符串表示裸路径，空数组表示转述证据，禁止把原始备注、枚举或对照摘要塞进引用。数值字段名是路径的一部分，用斜杠。
- 情绪面逐一引用回执 `context.mover_tickers` 里的异动代码令牌，保留板块前三的数值引用。技术面引用本档行情或信号，操作建议引用本档计划，风险提示引用本档风险状态。可用回执的 `coverage_refs` 确认读过对应资料，确认凭据只供校验。引用以后仍要说清自己的判断。
- 需要另算，只用本次 `clawock tool compute --arg expression='<expr>' --json` 回执（无需先跑 `--help`/`--list` 查表）。证据要和判断属于同一标的、同一口径。可直接用本档证据时就用，需要补查的按标的合批。优先内置搜索或 DeepSeek；Tavily 仅在开盘、收盘或有真实事件时用，带 `--bucket report`。

杠杆腿的同业比较、归因和均线看原股或跟踪指数。腿本身说明倍数、重置和衰减机制。报告和盘中定性判断衰减风险，点名实际标的，不报单票或多票月衰减数字。

## 成稿前五项硬闸自检（避免 submit 退回 revise）

1. **异动归因完整（情绪面）**：对 `context.mover_tickers`（及 `context.authoring.required_anomaly_attribution`）中的每只异动票，在 `▎情绪面` 用纯令牌 `[[/ctx/anomalies/i/ticker]]` 单独占位（不前置重复代码），并在同段覆盖**消息面/一手公告**（`mover_news`）、**情绪与同业面**（`peer_scan` 板块与排名对比）、**基本面/论点**（`mover_thesis` 或已知催化，无则明说未见新基本面变化）。
2. **情绪面覆盖**：已引用本代 `peer_scan` 板块全景（`top_3` 用斜杠路径如 `/top_3/0/pct_1d`，与持仓 `rank`），并覆盖 `context.news_cites` 列出的每只票。
3. **计划与风控覆盖**：`▎操作建议` 已引用 `plan_context`（或 `[[/ctx/plan_context|ack]]`）；有 `▎风险提示` 时已引用 `risk_debts`（或 `[[/ctx/risk_debts|ack]]`）；`▎技术面` 已引用行情/信号或 `[[/ctx/quote_coverage|ack]]`。
4. **禁写内部标识与重复占位**：可见散文不出现带下划线的程序键名或字段名（如 `driven_by`、`plan_context`、`risk_debts`、`risk_rule`），全部改写为中文交易语言（路径只留在 `[[/ctx/...]]` 内）；令牌前后不重复写代码、数字、正负号或单位。
5. **策略禁减仓**：`context.authoring.no_reduce_advice` 名单内的票绝不出现减仓、砍仓或止损建议，旧减仓计划只陈述与现行策略冲突并待复核。
