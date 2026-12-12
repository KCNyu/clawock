# 持仓工作台 · 字段审计与迁移

六个旧 hash 现在定位同一份文档中的区域。组合先绘制，随后按同一代完整数据加载持仓与回顾。风险、市场、计划提供横向比较。选择对照时把原卡移到持仓上方，清空选择或跳转时归位。字段表中的英文名指来源。组合优先承接跨市场数据，精确位置见下方索引。

## 字段去向

同一行字段共享落点。一级常显，二级点行展开，三级在持仓表上方选一张全市场对照卡，默认收起。长篇内容进原分区，默认展开，注明折叠除外。可选数据缺失沿用原状态。

|原入口与字段|重叠、口径与取舍|层级与目的地|
|---|---|---|
|Overview 总利润、已实现、浮动、当日、汇率、估值时点、走势、统计、市值、成本、现金|Reflect 有完整期间，美元等值与美港本币不可相加|首页一级主图和三本账，Reflect 期间为主|
|Overview 盈亏率、净值、当前和最深回撤、峰谷日期、决策和成交日期/票/动作|持仓可排序，Risk 分段更全，Reflect 有执行价。港元净值区别于利润|首页组合账本摘要从属，下列明细为主|
|Overview 判词、变化、异动、闸数、异常数、简报日期/摘要/归档、指数、相强、健康域、任务、黄金成本/报价/定投、搜索|盘中判词有独立时刻，不能替代当前行情|原首页一级，硬闸第二屏，任务按域展开|
|Holdings ticker、名称、状态、股数、成本、现价、市值、8日线、场次%、盈亏%、计数、投影日、排序说明|Signals 是因子场次，持仓当日金额含成交，场次涨跌按前收|一级主表，二级账本补本币浮盈金额、仓位当日|
|Holdings 异动票、名称、方向、幅度、价格、场次、归因、注释港时|首页简报只作预览，注释时刻独立于报价。原异动卡和技术栏合一|一级按绝对幅度索引，二级异动原卡，未匹配原位|
|Holdings 异常票、类型、严重度、详情|技术栏原先只取详情或类型，不能按票去重多条|一级异常索引和总数，二级逐条原文，未匹配原位|
|Holdings 热力日期、收益、迷你线、权重、平均信心、象限、加仓活动状态/证据、模拟差、真实/假设/跳过数|风险的组合权重与市场权重分母不同|一级热力、结构、活动、模拟摘要，策略曲线折叠|
|Risk 指令、趋势、违规票、条数、原因、动作、止损盯防、上限、制度理由、触发时刻、再入额度/名单|单票只取对应命中，未知与零分开|二级风险并列总权重、市场权重、代理，三级硬闸与制度共用 Risk 原卡|
|Risk 两市 beta、波动、夏普、保证金、告警、敞口、来源、估值依据、回本涨幅、月衰减、利润和净值高低点、位置、起跌/谷底/收复日、离峰额|单票回本为摘要，组合与区域、进行中与最深独立|二级风险，Risk 指标和恢复尺为主，依据和事件折叠|
|Signals 因子日、标签、RSI14、z20、距200线、吊灯距、目标权重、止损状态、52周位置、日高低、现价、振幅、缺测原因|代理用标的距离，非代理按当前价，原精度各自保留|二级技术与区间，三级盘面共用 Signals 表|
|Signals T+0 等级、原因、区间位置、缺口、ATR倍数、同行名、领先落后pp|同行场次与扫描时间独立|二级牌面和风险，三级盘面，同行全表仍在 Signals|
|Signals 制度、警示、更新时间、宏观、情绪、板块、日历、影响力、新闻标题/日期/来源/链接|逐票仅近期消息，48小时流与14日日历窗口不同|二级论点与消息，Signals 原语境和信息流为主|
|Plan 日期、观察对象、条件、价格/金额/百分比、是否触发、候选/等待/拒绝计数、结论、距高点、理由、所需证据、尺寸、形态、反论、证伪、盯防、出处|非持仓候选不能丢，金额线不能算价差|二级计划与论点，三级计划共用 Plan 三段|
|Plan 隐藏集中度、来源、时间线日期/动作/信心/理由|持仓只列最近三条，保留完整理由|二级计划与成交，Plan 历史折叠|
|Reflect 成交日、票、动作、股数、价、驱动、执行、情绪、已实现、T+1、统计分母|Overview 截取近期，单票只列前三条，成交与计划不按日期合并|二级成交，三级成交轨迹共用 Reflect 原卡|
|Reflect 区间回报、实现/浮动、变化、基准时效、净值、日/累计盈亏、30天评分、行为、辩论、执行对收盘、校准、结果、触发、驱动、来源、事件、地图、验证账|跨票验证集合独立于持仓|Reflect 原绩效、审计、地图和验证区|

## 操作与规范

保留原六个 hash、按钮定位、方向键和手机纵向滚动。首页轮播、归档、健康域/任务、黄金明细，持仓筛选、列排序、行展开、模拟，风险估值和回撤折叠，信号外链，计划历史，复盘市场选择、图表手势、辩论展开、地图点选和验证链接均在原处。异动横带改为换行索引，点击清空冲突筛选、定位并展开。工作台切换对照保留行与排序，离开归还同页原卡。

桌面宽表首列冻结，悬停高亮，Tab 到行后 Enter 或空格，证据等宽并排。手机原生选择器单手切换，行内证据单列，索引换行，表格仅在有边界的局部横滑，证据钉在可视宽度。长名称、时间、理由、来源和金额换行。沿用 --gutter 外线和卡片内线，分栏按整行量测。--space-1 至 5 为 4/8/12/16/24px，控件间距 8，行内 12，组间 16，列间 24。--fs-md 正文和标签，--fs-xs 次注，数值等宽 1.4 行高，标题用 --accent-ink，涨跌带符号，未知用破折号，触控下限 44px。

## 组合、市场和回顾

|字段与限制|落点|持仓关联|
|---|---|---|
|市场、期间、基准、可比天数、最佳/最差日、胜日、峰值、回撤、已实现、未实现、资金投入|组合 curve-card、recovery-card|金额分币种，回本按原价格和成本|
|日期、净值、日盈亏、累计、基准时效、区间、峰谷、汇率|组合 perf-equity-card、daily-performance|切换 combined、HK、US，保留独立轴与负利润回撤说明|
|beta、波动、Sharpe、保证金、集中度、持仓市值、地区占比、底层、杠杆、提示|组合 riskm、exposure-card|按各腿分母比较，单票证据仍标币种|
|宏观指标、收盘日、扫描时间、风向、情绪、风险条、事件类型、日期、时刻、标题、内容|市场 macro-card、catalysts-list，逐票日程|财报按代码匹配，共同日程标明无方向归因|
|资讯生成时间、来源、名称、代码、日期、正文、标题、链接、同业、影响者|市场 news-card 与板块，逐票论点与消息|港股按键，美股只标摘要代码提及，未匹配原文仍可查|
|自评、诚实度、行为、辩论、审计、命中数、分母、置信区间、Brier、触发、驱动、来源、时点|回顾 self-grade-card、calib-badge、plan-provenance|保留全样本与主动样本区别|
|日期、票、动作、信心、执行、理由、结果、T+1/5/20、证据来源、事件、缺测原因|回顾 decision-traces-card、decision-map-card、台账|逐票回看选中已提交账本中的标的，未关联的决策从全部记录进入|

## 界面规范

两条外线由 --page-limit 和 --gutter 定位，内线按 --card-inset 对齐。桌面组合分腿并排，持仓用固定首列保留行身份，证据按 --book-track 分栏。手机单列以便原位核对，表格容器窄于 760px 时读成带列名的记录，边界内平移保底，宏观日程用原生折叠避免每票重复占屏。时间线按票渐进披露。标题与正文分别使用 --leading-heading 和 --leading-body。细线用 --hairline，触控用 --target，次级表面用 --fill-inset，涨跌用 --positive 和 --negative。加载用 aria-busy，缺测与请求失败分开表达，重试复用代际核验。媒体查询保留断点字面量。

## 模板字段索引

从合并前后 site/index.html 的 id 逐个比对。下表包括容器、交互及其动态子字段，字段组语义见上表。没有删除数据字段。用 grep -nF 'id="字段名"' site/index.html 定位模板，再用 grep -nF '字段名' site/assets/js/dashboard.*js 查渲染器。

|模板 ID|原区域|现区域|
|---|---|---|
|last-updated|全局|全局|
|site-menu|全局|全局|
|refresh-btn|全局|全局|
|tab-hero|全局|全局|
|tab-drill|全局|全局|
|tab-risk|全局|全局|
|tab-market|全局|全局|
|tab-plan|全局|全局|
|tab-reflect|全局|全局|
|main|全局|全局|
|data-refresh-status|全局|全局|
|desk-rail|全局|全局|
|desk-rail-toggle|全局|全局|
|dr-compact|全局|全局|
|desk-rail-expanded|全局|全局|
|status-banner|全局|全局|
|sb-text|全局|全局|
|sb-time|全局|全局|
|dr-book|全局|全局|
|dr-session-us|全局|全局|
|dr-pnl-us|全局|全局|
|dr-session-hk|全局|全局|
|dr-pnl-hk|全局|全局|
|dr-followed|全局|全局|
|dr-grade|全局|全局|
|pager|全局|全局|
|panel-hero|hero|hero|
|hero-pnl|hero|hero|
|hero-sub|hero|hero|
|fx-rate-usd|hero|hero|
|fx-rate-hkd|hero|hero|
|hero-spark|hero|hero|
|hero-today|hero|hero|
|hero-rail|hero|hero|
|verdict-deck|hero|hero|
|verdict-deck-stage|hero|hero|
|overview-verdict-title|hero|hero|
|overview-status-banner|hero|hero|
|overview-sb-text|hero|hero|
|overview-sb-time|hero|hero|
|today-highlights|hero|hero|
|today-movers|hero|hero|
|deck-gates-title|hero|hero|
|overview-guardrail-count|hero|hero|
|overview-guardrail-directive|hero|hero|
|overview-guardrail-list|hero|hero|
|verdict-deck-dots|hero|hero|
|latest-brief-title|hero|hero|
|latest-brief-date|hero|hero|
|latest-brief-summary|hero|hero|
|latest-brief-link|hero|hero|
|market-asof|hero|hero|
|market-grid|hero|hero|
|market-rs|hero|hero|
|overview-anomaly-count|hero|hero|
|overview-anomaly-summary|hero|hero|
|data-health|hero|hero|
|dh-title|hero|hero|
|dh-meta|hero|hero|
|dh-cells|hero|hero|
|dh-panel-files|hero|hero|
|dh-panel-integrity|hero|hero|
|dh-panel-delivery|hero|hero|
|dh-todo|hero|hero|
|dh-board|hero|hero|
|dh-board-title|hero|hero|
|dh-board-sum|hero|hero|
|dh-jobs|hero|hero|
|dh-caption|hero|hero|
|gold-dca-card|hero|hero|
|gold-sub|hero|hero|
|gold-hero|hero|hero|
|gold-stats|hero|hero|
|gold-domestic|hero|hero|
|gold-london|hero|hero|
|gold-spark|hero|hero|
|gold-proj|hero|hero|
|gold-asof|hero|hero|
|portfolio-review|hero|hero|
|portfolio-legs|hero|hero|
|portfolio-history|hero|hero|
|curve-card|reflect|hero|
|kpi-floatpct|reflect|hero|
|kpi-floatpct-abs|reflect|hero|
|kpi-totalret|reflect|hero|
|kpi-totalret-abs|reflect|hero|
|kpi-netret|reflect|hero|
|kpi-netret-abs|reflect|hero|
|kpi-realized|reflect|hero|
|kpi-windays|reflect|hero|
|kpi-windays-sub|reflect|hero|
|kpi-bestday|reflect|hero|
|kpi-bestday-date|reflect|hero|
|kpi-worstday|reflect|hero|
|kpi-worstday-date|reflect|hero|
|kpi-maxdd|reflect|hero|
|kpi-maxdd-sub|reflect|hero|
|mkt-cards|reflect|hero|
|chart-realized|reflect|hero|
|delta-tbody|reflect|hero|
|perf-equity-card|reflect|hero|
|equity-title|reflect|hero|
|benchmark-stale|reflect|hero|
|chart-equity|reflect|hero|
|daily-performance|reflect|hero|
|dailypnl-title|reflect|hero|
|daily-pnl-window|reflect|hero|
|chart-daily-pnl|reflect|hero|
|riskm|risk|hero|
|risk-alert-count|risk|hero|
|risk-beta-us|risk|hero|
|risk-beta-hk|risk|hero|
|risk-vol|risk|hero|
|risk-sharpe|risk|hero|
|risk-margin|risk|hero|
|risk-alerts|risk|hero|
|exposure-card|risk|hero|
|expo-legs|risk|hero|
|expo-us|risk|hero|
|expo-us-title|risk|hero|
|expo-hk|risk|hero|
|expo-hk-title|risk|hero|
|expo-foot|risk|hero|
|recovery-card|risk|hero|
|breakeven-card|risk|hero|
|breakeven-list|risk|hero|
|ext-grid|risk|hero|
|ext-region-combined|risk|hero|
|ext-region-us|risk|hero|
|ext-region-hk|risk|hero|
|search-card|hero|hero|
|search-body|hero|hero|
|panel-drill|drill|drill|
|book-card|drill|drill|
|book-count|drill|drill|
|book-meta|drill|drill|
|book-filter|drill|drill|
|book-compare|drill|drill|
|book-result|drill|drill|
|book-context|drill|drill|
|book-table|drill|drill|
|book-tbody|drill|drill|
|book-note|drill|drill|
|book-heat-block|drill|drill|
|book-heat-meta|drill|drill|
|book-heat|drill|drill|
|today-action-card|drill|drill|
|movers-card|drill|drill|
|movers-scroll|drill|drill|
|anomalies-card|drill|drill|
|anom-count|drill|drill|
|anomaly-list|drill|drill|
|book-structure-card|drill|drill|
|chart-weight-conf|drill|drill|
|wc-unlabelled|drill|drill|
|add-campaign-card|drill|drill|
|add-campaign-status|drill|drill|
|add-campaign-body|drill|drill|
|add-campaign-evidence|drill|drill|
|shadow-portfolio-card|drill|drill|
|shadow-portfolio-toggle|drill|drill|
|shadow-portfolio-summary|drill|drill|
|shadow-portfolio-expanded|drill|drill|
|shadow-estimand-headline|drill|drill|
|shadow-portfolio-empty|drill|drill|
|shadow-coverage-note|drill|drill|
|shadow-portfolio-content|drill|drill|
|shadow-diff-usd|drill|drill|
|shadow-diff-hkd|drill|drill|
|chart-shadow-usd|drill|drill|
|chart-shadow-hkd|drill|drill|
|shadow-fill-real|drill|drill|
|shadow-fill-ohlc|drill|drill|
|shadow-fill-close|drill|drill|
|shadow-fill-skipped|drill|drill|
|shadow-constraint-note|drill|drill|
|shadow-asof|drill|drill|
|panel-risk|risk|risk|
|guardrail-card|risk|risk|
|guardrail-count|risk|risk|
|guardrail-trend|risk|risk|
|guardrail-directive|risk|risk|
|guardrail-list|risk|risk|
|regime-card|risk|risk|
|lev-regime-card|risk|risk|
|lev-regime-badge|risk|risk|
|lev-regime-label|risk|risk|
|lev-regime-cap|risk|risk|
|lev-regime-rationale|risk|risk|
|lev-regime-trigger|risk|risk|
|lev-regime-us|risk|risk|
|lev-regime-asof|risk|risk|
|reentry-card|risk|risk|
|reentry-powder|risk|risk|
|reentry-list|risk|risk|
|panel-market|market|market|
|macro-card|market|market|
|regime-badge|market|market|
|risk-banner|market|market|
|macro-freshness|market|market|
|market-holdings|新增|market|
|macro-row|market|market|
|sentiment-drill|market|market|
|tape-card|market|market|
|quant-card|market|market|
|quant-asof|market|market|
|quant-table|market|market|
|quant-tbody|market|market|
|quant-edge|market|market|
|t0-card|market|market|
|t0-asof|market|market|
|t0-table|market|market|
|t0-tbody|market|market|
|t0-note|market|market|
|relative-market|market|market|
|sector-context-asof|market|market|
|sector-narrative|market|market|
|sector-context|market|market|
|peer-div-asof|market|market|
|peer-div-list|market|market|
|news-card|market|market|
|catalysts-list|market|market|
|infl-roster|market|market|
|infl-asof|market|market|
|infl-summary|market|market|
|infl-feed|market|market|
|news-digest|market|market|
|panel-plan|plan|plan|
|watch-levels-card|plan|plan|
|watch-levels-date|plan|plan|
|watch-levels-list|plan|plan|
|add-side-card|plan|plan|
|add-side-body|plan|plan|
|bear-cases-card|plan|plan|
|bear-cases-body|plan|plan|
|bear-src|plan|plan|
|hidden-conc-card|plan|plan|
|hidden-conc-body|plan|plan|
|hidden-conc-src|plan|plan|
|plan-timeline|plan|plan|
|panel-reflect|reflect|reflect|
|self-grade-card|reflect|reflect|
|honesty-card|reflect|reflect|
|honesty-body|reflect|reflect|
|behavioral-review-card|reflect|reflect|
|br-verdict|reflect|reflect|
|br-points|reflect|reflect|
|br-src|reflect|reflect|
|debate-card|reflect|reflect|
|debate-body|reflect|reflect|
|debate-src|reflect|reflect|
|decision-audit-card|reflect|reflect|
|audit-asof|reflect|reflect|
|timing-zones|reflect|reflect|
|timing-events|reflect|reflect|
|calib-badge|reflect|reflect|
|brier-val|reflect|reflect|
|brier-meta|reflect|reflect|
|brier-tier|reflect|reflect|
|alpha-line|reflect|reflect|
|plan-total|reflect|reflect|
|plan-total-sub|reflect|reflect|
|plan-followed|reflect|reflect|
|plan-followed-sub|reflect|reflect|
|plan-winrate|reflect|reflect|
|plan-winrate-sub|reflect|reflect|
|plan-brier|reflect|reflect|
|plan-brier-sub|reflect|reflect|
|plan-provenance|reflect|reflect|
|plan-bucket-bars|reflect|reflect|
|plan-trigger-bars|reflect|reflect|
|plan-driver-bars|reflect|reflect|
|shadow-card|reflect|reflect|
|chart-ai-winrate|reflect|reflect|
|decision-traces-card|reflect|reflect|
|trace-stats|reflect|reflect|
|trace-list|reflect|reflect|
|decision-map-card|reflect|reflect|
|dm-horizon|reflect|reflect|
|decimap|reflect|reflect|
|dm-kpi|reflect|reflect|
|dm-expand|reflect|reflect|
|dm-reset|reflect|reflect|
|dm-actions|reflect|reflect|
|dm-actionnote|reflect|reflect|
|dm-board|reflect|reflect|
|dm-scale|reflect|reflect|
|dm-caveat|reflect|reflect|
|dm-degradation|reflect|reflect|
|dm-timeline-note|reflect|reflect|
|dm-ticker|reflect|reflect|
|dm-timeline|reflect|reflect|
|dm-undated|reflect|reflect|
|ledger-card|reflect|reflect|
|ledger-title|reflect|reflect|
|ledger-asof|reflect|reflect|
|ledger-body|reflect|reflect|
|dm-scrim|全局|全局|
|dm-drawer|全局|全局|
|dm-close|全局|全局|
|dm-drawer-body|全局|全局|
|build-status|全局|全局|
|review-ledger|新增|reflect|
|review-filter|新增|reflect|
|review-status|新增|reflect|
|review-entries|新增|reflect|
|review-more|新增|reflect|

### 逐笔数据来源

地图超过预算可能只剩矩阵。展开逐笔回顾时，以 decision_metrics.provenance.ledger 的 public_source_verified 和 40 位 source_ref 读取固定提交的 offhost/memory/decisions.jsonl。按 ticker 精确筛选，每次展示 25 笔。摘要保留 plan_date、ticker、action、evaluation.status 和 benefit_t1_pct、benefit_t5_pct、benefit_t20_pct，零与缺测分开。点开后逐键列出原始字段，包括 decision_id、episode_id、created_at、condition、confidence、rationale、execution、evaluation 中的场次和原因。账本结算可能早于评分内存结算，保留两者的出处与状态。无核验版本或请求失败时明示原因，不用最新版本冒充。
