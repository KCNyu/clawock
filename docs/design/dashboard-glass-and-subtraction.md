> **已废止（2026-12-23）** 本文仅供历史查阅。现行 Dashboard 样式以 [Dashboard CSS 规范](dashboard-css-spec.md) 为唯一依据。

# Clawock Dashboard — iOS 26 Liquid Glass 光学层级与同类看板合体设计说明

## 当前材质与导航（取代下文旧的光效与控件配方）

### 问题与布局决策

- 横排站点链接与六个视图标签形似，窄屏又改变排列顺序。站点切换统一为右对齐、向下展开的单列列表，当前位置带勾，外链带箭头。展开时让正文下移，收起释放全部空间。代价是打开时暂时减少可读高度，横屏上限为视口高度的 45%，菜单内部可滚动。保留原生 details、Escape 回焦和外部点击关闭。参照 [W3C 展开式导航](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/examples/disclosure-navigation/)。
- 宽屏顶栏中间空置，标签挤在左下。1280px 起把视图居中放入同一行，小屏保留第二行和滑动切换。统一 30px 控件外观，触屏保留 44px 点击区。选中用蓝色透镜，悬停减弱，按压加深，键盘焦点独立描边。
- 总览的行情与指标边界弱，复盘数据缺少分组。指标区用第二级底色，金额用等宽数字，标题、正文、注释按 16、13、12px 排版。11px 留给紧凑辅助信息。以 4px 为间距基准，卡片内距上限 24px，圆角按控件、小组、浮层、卡片分为 8、10、12、16px。
- 持仓表头边界过淡，风险页两列密度失衡，信号页灰底嵌套，计划页日期在 50px 列里折断。加强表头分隔，平衡风险列宽，信号按指标分格，手机日期与条件上下排列。表格参考 [Carbon 表格密度](https://carbondesignsystem.com/components/data-table/usage/)。
- 避免大面积灰色叠加。深浅共用蓝色层次，玻璃仅在导航和浮层做背景模糊，数据底保持不透明。保留盈亏语义色、时间轴与各视图独立滚动。验收对比 390 和 1440px 深浅六视图、菜单、表头净距、触控和滚动终点，另测 320px 窄屏。

## 历史设计记录

> 设计评审入口与回滚锚点。基于 Apple iOS 26 HIG **Liquid Glass** 双层光学规范（`komako-workshop/stringers/design-md/apple/DESIGN.md`）与流体交互原则，浅色采用冷中性画布（Light `#F3F6F9` + 顶部静态冷蓝光晕 `--air-top/side` + 顶栏下方缓慢漂移的冷蓝/天青光场 `body::before` + 首屏 `glass-glint` 掠光）与柔和品牌蓝（`#1E71B3`），控件去可见描边、靠通透玻璃与柔和明度差融为一体；深色保留暖黑曜石（Dark `#0B0B0D`）色彩纪律，在守住全部性能门禁的前提下对六个视图中的同类看板做结构减法（**零删除字段、只换承载形式**）。

---

## 1. 为什么 #4304 砍掉流内玻璃是对的，以及本版为什么能安全加回来

为了避免下一轮迭代再次「因为掉帧一刀切掉全部玻璃」或「把卡片做成磨砂导致掉帧」，把性能边界写死在这里：

1. **上一版（#4294 / #4304）砍掉流内玻璃是正确的**：
   - 旧版（#4297 之前）把 `backdrop-filter: blur(22–30px)` 放在流内大面积内容卡（如 `.hero-deck`、`1400×450px`）上，且叠加 `body::before` 60 秒全屏漂移光斑、`glass-glint` 扫光动画与 34px 重投影。
   - PR #4294 实测：在 `.hero-deck` 上悬停擦拭走势图 `.hs-scrub` 时，因为指针读数更新落在模糊表面内部，每帧重算整块大面积 `backdrop-filter`，桌面悬停帧间隔从 **16.7ms 恶化到 ~50ms**；临时全局关掉 `backdrop-filter`（即 `tests/dashboard_perf.cjs` 的 `noBlur` 对照组）立刻掉回 **16.7ms**。
   - 同时，从 Apple iOS 26 HIG 看，**把内容卡片做成毛玻璃本来就是反模式**（*"glass floats over content; content never becomes glass"*）：白玻璃压在浅底卡片上既看不出折射，又降低数字可读性。
2. **本版为什么能把玻璃高级感加回来、且不欠性能债**：
   - **严格双层分离**：内容层（所有 `.card` / `.reading-group` / 表格行 / 列表行）**永远保持不透明、零 `backdrop-filter`**。悬停 `.hs-scrub`、展开持仓行、滚动内容卡片都不触发流内模糊重算。
   - **真 `backdrop-filter` 严格限定在边缘功能件与按需浮层（视口覆盖 ≤15%）**：
     - **吸顶玻璃层 / 浮出功能件**（顶栏玻璃区、`.site-menu-panel` 下拉菜单、`.dm-drawer` 决策详情抽屉、`.native-equity-tooltip` 悬浮读数）：只在真实有内容从下方滑过或浮在内容之上的光学层启用真 `backdrop-filter`，模糊半径与饱和度按桌面/移动分档收敛（避免过度采样）。
     - **流内分段控件与胶囊**（桌面/移动 `.tabs` 选中透镜、`.site-menu-btn`、`.desk-rail`、`.mkt-seg`、`.dm-seg`、`.filter-tabs`、`.deck-dots`）：采用**光学玻璃配方**（半透明基底 + 顶部 1px 镜面高光边 `--spec-rim` + 微顶光渐变 `--glass-sheen` + 精细接触阴影），**不施加流内 `backdrop-filter`**，视觉与顶层玻璃同一光源，Compositor 代价为 **0ms**。
     - **内容层同光语汇**：内容卡片不加 `backdrop-filter`，改用 **同心圆角阶梯**（外卡 `--radius-lg: 14px` → 浮层 `--radius-float: 12px` → 内块 `--radius: 10px` → 芯片 `--radius-sm: 6px` / 胶囊 `999px`）、**0.5–1px 顶缘镜面描边**（`inset 0 1px 0 var(--spec-1)`）与 **极轻环境悬浮投影**，让内容层与玻璃层共享同一束顶光；画布采用**静态低对比空气光**（无动画、ΔL < 4，零每帧重绘开销），给透明玻璃提供真实可折射的微光基底。
   - **硬性能门禁校验**：所有真模糊表面均以 `tests/dashboard_perf.cjs` 的 `noBlur` 对照组做 A/B 实测（`hoverMs` 中位数 ≤ 16.7ms、`scrollMs` 中位数 ≤ 16.7ms、`dropRate` & `hoverDropRate` ≤ 5%）。实测表明：桌面 1440px 下整条 `.topbar` 采用 `blur(18px)` 时，`hoverDropRate` 升至 4.76%（p95 20%）逼近门禁；收敛至 **`--blur-topbar: blur(10px) saturate(165%)` + `contain: layout style`** 并收紧卡片环境影扩散半径后，桌面 `hoverMs`/`scrollMs` 均锁定 **16.7ms**（与 `noBlurMs` 16.7ms 持平），`hoverDropRate` 降回 **0.0%**（p95 2.44%）、`dropRate` 降至 **2.44%**（p95 4.76%），移动端 390px 双路径掉帧率均为 **0.0%**。后续维护切勿将 `--blur-topbar` 盲目调回 ≥18px 或给任何流内 `.card` 添加 `backdrop-filter`。

---

## 2. iOS 26 Liquid Glass 表面分层清单

| 表面 / 组件 | 所属层级 | 材质配方 | 真 `backdrop-filter` | 性能与无障碍约束 |
|---|---|---|---|---|
| `body` / `body::before` 画布与开屏浮光 | 0 · Air（空气底与浮光） | Light：非白冷中性画布 `#F3F6F9` + 顶栏后方静态冷蓝/天青光池（`--air-top`/`--air-side`）+ 中性光池（`--bg-glow*`）+ 顶栏下方 `body::before`（`inset: 120px -10% -10% -10%`）三团冷蓝/冰蓝/天青光场（`--aura-1..3`，仅光团处带色、不整页染蓝）配 `aura-drift`（60s `translate3d` 缓漂）与首屏 `.is-first-paint .hero-deck::after`（`glass-glint` 900ms 掠光）；Dark：暖黑曜石 `#0B0B0D` 不变、无动画 | 否 | `body::before` 严格位于 `.topbar` 下方且仅向下/水平平移，避免逐帧触发顶栏 `backdrop-filter` 重糊；`aura-drift` 仅在 `(prefers-color-scheme: light) and (hover: hover) and (pointer: fine)` 启用，触屏/移动静止零开销；`prefers-reduced-motion` 关动画、`prefers-reduced-transparency` 隐藏光池与掠光 |
| `.card` / `.hero-deck` / `.verdict-deck` / `.overview-strip` | 1 · Clear Glass / Content（内容层） | Light：按厚度分档半透明白玻璃（`--glass-deck` 64% → `--glass-panel` 60% → `--glass-card` 50% → `--glass-thin` 42%）+ `--sheen-1/2` + 1px 顶缘高光 `--spec-1` + 冷墨轻影；Dark：保持不透明 `--surface-1` | **严禁** | 卡片背后仅平滑光池，不加流内 `backdrop-filter`，保证 `hoverMs` / `scrollMs` ≤ 16.7ms；卡内明细井用不透明 `--fill-inset` 防止透叠降对比 |
| `.topbar`（吸顶主栏） | 2 · Floating Glass（顶栏玻璃） | Light：`rgba(248,250,252,.64)` + 轻量 `--glass-sheen` + 无底部硬描边（仅顶缘微光与极淡底部漫射冷影）；Dark：`var(--surface-0) 76%` 不变 | 是（`--blur-topbar`，实测过门禁；`prefers-reduced-transparency` 下转实色 `--surface-0` + 底边） | 仅边缘条带（≤12% 视口）；`contain: layout style`；不与 `.hs-scrub` 及漂移光场重叠 |
| `.tab-btn.active` / `.site-menu-btn` / `.mkt-seg` / `.mkt-seg-btn.active` / `.dm-seg` / `.dm-seg button[aria-pressed="true"]` / `.dm-controls button` / `.dm-actionbar button` / `.filter-tab[aria-pressed="true"]` / `.deck-dots` / `.panel-load-retry` | 2 · Seamless Optical Glass Controls（无边框融体玻璃控件） | Light：**去可见外描边**（`--glass-border: transparent`、`--shadow-control: none`、`--shadow-seg-track: none`）。`.site-menu-btn` 常态全透明融入顶栏（借 `▾` 箭头表下拉，悬停/展开浮现 `--glass-lens` 46% 白玻璃与柔影）；卡内轨道与独立文字按钮用 `--glass-track`（`rgba(18,33,48,.045)` 轻冷底）保可点击线索；激活透镜用 `--glass-lens`（46% 白）+ 顶缘微光 + 柔散冷影 + 字重 `600`（标签页另配品牌蓝底条）；`.deck-dots` 用 `--glass-pill`（24% 白、无影无框）；Dark：保持原有暖黑曜石胶囊与边线不动 | **否**（光学玻璃配方；避免与 `.topbar` 嵌套双重模糊或在纯平滑底上空转模糊） | 0ms 嵌套模糊代价，消除按钮生硬描边；文字在 `--bg` 与峰值光池上实测 14.36–17.22:1（远超 AA），`:focus-visible` 焦点环 3.30–3.96:1（≥3:1）；`prefers-reduced-transparency` 下回退实色 `--surface-2` + `--border-subtle`；`.refresh-btn`/`.dm-close` 维持无外圈纯图标契约 |
| `.site-menu-panel` / `.dm-drawer` / `.native-equity-tooltip` | 2 · Floating Glass（浮层/抽屉/读数） | Light：`--glass-float`（76% 透白）+ `--glass-sheen` + **无深色外框**（`--glass-border: transparent`），以顶缘 1px 透白高光与宽幅漫射浮影（`--shadow-float`）区分层级；Dark：`var(--surface-1) 76%` 不变 | 是（`--blur-card`：`blur(16px) saturate(175%)`） | 按需出现；76% 透白在移动端菜单盖住标签文字时仍保持清晰可读；`--accent` 在峰值光池上 ≥ 4.81:1；`prefers-reduced-transparency` 下转实色加 `--border-strong` |

色彩、实色例外与无障碍纪律：
- Light 基底为冷中性 `#F3F6F9` + 局部冷色光池，强调色沿用 #4306 的柔和品牌蓝（`--accent: #1E71B3` / `--accent-ink: #13568F` / `--focus: #2B82C6`）；Dark 暖黑曜石基底与全部语义色阶（`--positive` / `--negative` / `--warning`）保持不动。
- **保留实色/无底框的极少数控件与理由**：`.skip-link`（焦点时浮在任意顶栏文字上方，需实色 `--surface-0` 保 AAA 可读）、`.dm-actionbar button[aria-pressed="true"]`（移动端决策地图激活筛选态，用实色 `--accent` 配浅字保 4.93:1 AA）、`.status-banner`（高优先告警条保留 82% `--accent-soft` 保 4.55:1 AA）、`.inset-block`/表格表头等卡内数据井（用不透明 `--fill-inset` 避免透叠降对比）、以及 `.refresh-btn`/`.overview-jump`/`.shadow-toggle` 等无框纯文字/图标动作控件。
- 所有新增颜色/透明混合均以 `:root` token 声明（零规则内硬编码字面量），全部带色芯片在 5 级表面满足 WCAG AA ≥ 4.5:1。
- 所有交互动效严格使用既有 `--duration-*` / `--ease-*` 与 `--press-scale`，`:hover` 全部包在 `@media (hover: hover) and (pointer: fine)`，每个 `:hover` 配对 `:focus-visible`。

---

## 3. 减法设计：同类看板合体方案与字段零丢失映射

目标：**只合并同源、同语义、同粒度的同类看板**，绝不强拼不相关卡片；**所有 39+ 模板 ID、六个旧 hash（`#hero #drill #risk #market #plan #reflect`）与全部 296 个已填充 DOM 数据字段一个不少**，只是换为更紧凑、少边框割裂的载体。

### 3.1 各视图合体前后对照（顶层 `.card` 张数：26 → 20，−23.1%）

| 视图 | 合体前顶层 `.card` | 合体后顶层 `.card` | 合并的同类项（同源 / 同语义） | 新承载形式 | 明确不合并的项与理由 |
|---|---|---|---|---|---|
| **Overview (`#hero`)** | 7（+1 strip） | **6**（+1 strip） | `#data-health`（数据健康） + `#search-card`（搜索可见性）→ **系统与站点健康联合卡**（`.hero-ops-group`） | 同一张 `.card.reading-group` 内以 1px 发丝线分为上下两段：上段数据健康（数据面/体检/成品/定时任务），下段站点搜索可见性 4 格指标（保留 `#search-card` 独立区，不混入 `#dh-meta`） | `.hero-deck`、`#verdict-deck`、`.latest-brief-card`、`.overview-strip`、`#gold-dca-card`、`#portfolio-review` 各自回答不同投资问题，保持独立 |
| **Holdings (`#drill`)** | 4 | **3** | `#add-campaign-card`（加仓活动回放与证据） + `#shadow-portfolio-card`（全量建议政策模拟）→ **策略回放与模拟联合卡** | 保留外层 `#shadow-portfolio-card.card.desktop-wide` 契约，上段常显 `#add-campaign-card`（两列状态与证据），下段以发丝线衔接默认折叠的 `#shadow-portfolio-toggle` 政策模拟展开区 | `#book-card`（持仓宽表+日收益热力）与 `.split-drill-pair`（今日异动｜仓位×信心）职责清晰，维持独立 |
| **Risk (`#risk`)** | 3 | **3** | 顶层保持既有 3 张组合卡；内部将 `#regime-card` 中的 `#lev-regime-card`（杠杆刻度盘）与 `#reentry-card`（再入场雷达）视觉与密度收敛为统一紧凑仪器组 | `#lev-regime-card` 与 `#reentry-card` 针对同一批杠杆标的（HSTECH / RKLX / SPCH）的触发线与再入场进度，收紧垂直间距、以细发丝线衔接成同一套杠杆触发读数 | 3 张顶层卡（硬闸与制度 / 指标与敞口 / 回撤与回本）已充分分组且各自语义正交，不为凑数强行合并 |
| **Signals (`#market`)** | 3 | **2** | `#macro-card`（宏观与情绪） + `#relative-market`（行业与同行） + `#news-card`（日程与消息）→ **市场语境与消息面联合卡** | 上段横向展示 `#macro-card`（宏观指数条 + 情绪拆解），发丝线下接双栏 `#relative-market`（板块全景 + 同行背离）｜`#news-card`（催化剂日程 + 影响力雷达 + 48h 新闻折叠） | `#tape-card`（量化因子 + T+0 牌面）为逐票技术盘面表，与市场外部语境分层清晰，保持独立宽卡 |
| **Plan (`#plan`)** | 3 | **2** | `#bear-cases-card`（唱反调） + `#hidden-conc-card`（隐藏集中度）同属每日简报 LLM 风险审视卡 → 并入主计划卡下段双栏 | 顶层 `#panel-plan` 仅剩 2 张卡：卡 1「今日计划与风险审视」（上段 `#watch-levels-card` + `#add-side-card`，下段双栏 `#bear-cases-card`｜`#hidden-conc-card`）；卡 2「计划时间线」 | 「今日计划」与「历史计划时间线」时间维度不同，保持 2 卡节奏 |
| **Reflect (`#reflect`)** | 6 | **4** | ① `#curve-card`（回报 KPI + 分市场 + 已实现 vs 浮动 + Delta） + `#perf-equity-card` / `#daily-performance`（净值走势 + 每日盈亏）→ **组合绩效与走势联合卡**<br>② `#decision-traces-card`（逐笔成交） + `#decision-map-card`（决策地图）→ **决策轨迹与地图联合卡**<br>③ `#self-grade-card` 内 7 块散落网格收敛为「30日计分校准 / 执行择时 / 质性复盘」三段紧凑布局 | ① 上段绩效总览、发丝线下接双栏 Equity Curve｜Daily P&L，全量共享同一套 USD-eq 全期绩效语境<br>② 保留「决策轨迹」`.sect-divider` 分节，下方卡 1 合体「逐笔成交 + 决策地图」（单笔明细与全部信号矩阵同源对照），卡 2 保留独立「验证台账 `#ledger-card`」 | `#self-grade-card`（30日 AI 自评与复盘）与 `#ledger-card`（独立统计假设检验台账）各有独立周期与方法论，不强行并入绩效或轨迹卡 |

### 3.2 字段零丢失对应表（对照 `docs/design/dashboard-workspace.md`）

| 原独立卡 / 区域 ID | 合体后位置与父容器 | 信息形态变化 | 字段保真核对 |
|---|---|---|---|
| `#data-health` + `#search-card` | Overview `.card.hero-ops-group.reading-group` | 两卡合并为同卡上下分节，减少 1 层外框与尾部孤卡 | 4 领域健康读数、待办、定时任务板、搜索 4 格指标（曝光/点击/收录/排名）全部保留原 ID |
| `#add-campaign-card` + `#shadow-portfolio-card` | Holdings `#shadow-portfolio-card.card.desktop-wide` | 上段常显 Add Campaign，下段发丝线接默认折叠的政策模拟展开条 | campaign 状态/腿/证据与政策模拟摘要/双币净值图/4 类成交计数全部保留原 ID |
| `#lev-regime-card` + `#reentry-card` | Risk `#regime-card`（卡 1 右栏） | 紧凑发丝线仪器排版，消除多余空白 | HK HSTECH 制度/触发线、US 2x 单股、待布局弹药与 3 条进度尺全部保留原 ID |
| `#macro-card` + `#relative-market` + `#news-card` | Signals 卡 1 `.card.desktop-wide.reading-group.market-context-group` | 宏观情绪条置顶，下方双栏并置行业同行与日程消息；`renderPeerDivergence` 空态仅隐藏自身 `.sub-block` 不影响整卡 | 宏观指数/情绪/板块全景/同行背离/14 日催化/影响力雷达/48h 新闻全部保留原 ID |
| `#hidden-conc-card` + `#bear-cases-card` | Plan 卡 1 `.card.lead.reading-group` 下段双栏 | 取消 `#hidden-conc-card` 单独全宽外卡，与同源 `#bear-cases-card` 并排成 LLM 风险反方双栏 | 触发位、加仓面、唱反调（含证伪折叠）、隐藏集中度（含出处）全部保留原 ID |
| `#curve-card` + `#perf-equity-card` + `#daily-performance` | Reflect 卡 1 `.card.desktop-wide.reading-group.perf-unified` | 绩效 KPI / 分市场 / 已实现 vs 浮动 / Delta 与净值曲线 / 每日盈亏合为一张连续绩效板 | 8 格 KPI、US/HK 分市场、3 张 ECharts 图、Delta 表、市场切换器全部保留原 ID |
| `#decision-traces-card` + `#decision-map-card` | Reflect 分节下卡 1 `.card.desktop-wide.reading-group.traces-unified` | 单笔成交轨迹与全局决策地图同卡上下衔接；`renderDecisionTraces` 空态仅隐藏 `#decision-traces-card` 自身 | 逐笔统计与展开行、决策地图 t1/t5/t20 矩阵、时间线与抽屉全部保留原 ID |
| `#self-grade-card` 内部 7 块 | Reflect 卡 2 `#self-grade-card` | 顶部合并「30 日诚实摘要 + 校准 Brier」紧凑条，中段「计划复盘 + AI 胜率图 + 择时审计」，底段「行为复盘 + 辩论留痕」 | 7 个子块及所有内嵌折叠明细与图表全部保留原 ID |

---

## 4. 回滚锚点

本设计改动严格收敛于 `site/` 静态资源（`index.html`、`assets/css/dashboard.css`、`assets/js/dashboard.{render,charts,hero}.js`）与 `docs/` 设计文档，不触碰数据生产者、账本、排程、投递与构建链。如需回滚至 #4304 基线，对合并 commit 执行单条 `git revert <merge-sha>` 并推送 `master`（Pages 自动重建部署）即可。

## 日周切换与信息层次（后续修订）

- Reflect 的盈亏图默认日度。切到周度沿用同一市场、币种、累计窗口和图例，按交易日所在周的周一分组。只合计去重后的日盈亏，缺汇率保留未知。图下注明最新周实际覆盖日期和盈利日占比，窗口两端可能是不完整周。组合视图的决策和风控驱动数仅来自最近决策样本，不推算全周成交。
- 蓝色保留给导航和美股，港股用紫色。正负金额保留符号并强化绿红对比，警示用琥珀色。判定标签使用浅色底和文字双重提示，不增加流内模糊。
- 个股情绪直接列出各标的，只展开标题来源。板块联动股和行为复盘要点直接阅读。删除空联动股占位和重复情绪汇总。历史极值金额可以换行，窄屏逐笔配对表按记录纵排，保留五个列名和数值。 辩论摘要展示动作，完整判词只在详情出现。计划长理由整段展开，短理由直接阅读。
