> **已废止（2026-12-23）** 本文仅供历史查阅。现行 Dashboard 样式以 [Dashboard CSS 规范](dashboard-css-spec.md) 为唯一依据。

# Clawock Dashboard Redesign — Editorial Financial Broadsheet × Precision Instrument

> 设计评审入口与回滚锚点。基于 `komako-workshop/stringers/design-md` 品牌设计系统资料库完成选型与综合，面向 Clawock 港美双市场实盘投资决策工作台（`site/index.html`、`site/assets/css/dashboard.css`、`site/assets/js/dashboard.{hero,render,charts}.js`）。

## 1. 现状诊断：为什么 #4297「还行但不够惊艳」

#4297 已完成多栏信息架构与第一轮文字收敛，且无流内 `backdrop-filter`，但对照成熟金融与工具设计系统复核实际渲染截图（1440×900 / 390×844，浅/深两套主题），仍有五个结构性短板使其读起来像「泛 SaaS 磨砂卡片模板」而非「专业金融工作台」：

1. **视觉噪音与残留玻璃拟态**：`body` 背景保留三层大面积径向光晕与 60 秒漂移的 `body::before` 霓虹光斑；卡片使用半透明 `--glass-panel`、高光扫光动画（`glass-glint`）、顶缘 `--sheen-1/2` 反光与 34px 大面积投影（`--shadow-card`）；顶栏底部拖着 14px 雾化渐隐阴影（`.topbar::after`）。画面发「糊」，数字主体被背景噪音稀释。
2. **冷蓝赛博深色 + 冰冷医疗灰浅色**：深色模式是 `#05070C` / `#131E2C` 蓝灰底配高饱和电光青 `#36A3FF`；浅色模式是 `#F3F6F9` 灰底叠 16px 大圆角白卡 + 重投影——恰是 Stripe Sail 规范明确指出的反模式（*「灰底 + 圆角白卡 = iOS 设置页」*）。
3. **大号数字误用等宽字体 & 中英混排落入等宽**：首屏主盈亏 `-$5,885` 与次级大数使用 `var(--mono)`，逗号两侧出现明显空洞（`-$5, 885`），像命令行日志而不像财务报表；`已实现 +$3,325`、`美股 12-11` 等含中文行也整行套用 `var(--mono)`，造成中文字符间距松垮。
4. **卡片套卡片（Card Soup）割裂版面**：Overview 8 个区块全以 16px 大圆角浮空投影卡纵向堆叠；`#hero-spark` 被装进 14px 圆角内凹塑料槽（`.hs-plot`），缺乏基准刻度与终点读数点；`#today-highlights` 是一堆松散灰底圆角 chip 漂浮在留白盒子里；Holdings 宽表被锁在厚边距投影卡内部。
5. **长表/长文本仍有可收敛冗余**：`Reflect` 内的逐笔成交时点配对表（`#timing-events`）默认整表摊开在两栏子卡中撑高页面；`Signals` / `Plan` 卡片之间仍有过多嵌套圆角与重复边框竞争视线。

---

## 2. 资料库选型与取舍（`stringers/design-md`）

从 300 份品牌规范中按「高密度金融数据 × 编辑式连续版面 × 长期耐看的精密工具」三个维度，定向精读 7 份代表规范（Financial Times、Ramp、Stripe、Linear、Braun、Mercury、Bloomberg），最终确立 **5 份主干规范 + 2 份局部校验规范** 的明确分工：

| 品牌规范 | 所属维度 | 本次采用的核心设计资产 | 明确舍弃的部分与理由 |
|---|---|---|---|
| **Financial Times** (`financial-times`) | 金融大报编辑版面 | 暖纸张质感、发丝线分栏替代投影浮卡、克制单强调色语法（Oxford 机构蓝）、图表水平细网格 + 终点实心读数点 | 舍弃标志性三文鱼粉 `#FFF1E5`（识别度过强且干扰红绿盈亏辨识）；舍弃中文大号衬线（零外链字体预算）；用 1px 强发丝线替代 4pt 粗黑边（遵守 `test_no_block_carries_its_state_on_a_side_stripe`） |
| **Ramp** (`ramp`) | 现代财务报表 | **大数字禁用 Mono**（≥20px 数值一律无衬线 + `tabular-nums` + 紧字距，`var(--mono)` 仅限纯 ASCII 代码/日期/≤13px 紧凑表列）；暖沙白底 `#F5F2EC` + 锐利纸面层级；紧凑小圆角（4/6/8px）财务报表几何 | 舍弃霓虹荧光黄 `#E4F222` 高亮条（浅色对比度不足且与红绿盈亏信号冲突） |
| **Stripe** (`stripe`, Sail Dashboard) | 金融仪表盘与仪器图表 | 「结构来自发丝线与留白，而非卡片套卡片」；图表必须像仪器（水平细网格、零轴线、终点圆点与悬浮读数）；**Horizontal Metadata Strip** 替代松散 chip 堆；「一个事实只占一处」；全部标签保持自然大小写（禁用全大写） | 舍弃品牌亮紫 `#625AFA`（SaaS 支付印记过强）；补齐深色模式 |
| **Linear** (`linear`) | 精密工作台深色与克制排版 | **暖黑曜石深色基底**（`#0B0B0D` → `#121215` → `#18181C` → `#1F1F25` → `#27272E` → `#303038`，彻底去除冷蓝发光雾）；中文标题字重克制在 600 以内；「保留密度，卸除压迫感」 | 舍弃底部浮空毛玻璃胶囊 tab 栏（Clawock 需顶栏 6 视图直达 + 移动端横向滑屏 pager，且流内禁 blur） |
| **Braun** (`braun`) | 精密仪器表面与信号纪律 | **哑光无反光表面**（彻底清除 `--glare`、`--sheen`、`glass-glint`、径向光斑与大投影，仅留极轻发丝边界）；**颜色只做信号不做装饰**（红绿仅用于盈亏/状态点/风险硬闸）；精密刻度尺与零轴柱质感 | 舍弃单色黄键帽与禁用折线图规则（组合净值/走势折线是 Clawock 核心资产） |
| *Mercury / Bloomberg*（辅助校验） | 余额层级 / 终端密度 | 取 Mercury「中文严禁进等宽字体、每屏一个主导余额大数」与 Bloomberg「右对齐等宽数字栅格、每一像素承载数据」两项底线校验 | 舍弃 Mercury 无红绿涨跌色约束及 16px 移动大圆角卡；舍弃 Bloomberg 纯黑 `#000` + 琥珀橙全屏终端语法 |

---

## 3. 设计系统落盘规范（Tokens & Constraints）

全部取值严格落在现有 CSS token 体系与 CI 门禁内（`tests/test_dashboard_css_tokens.py`、`tests/test_dashboard_contrast.py`、`tests/test_dashboard_component_language.py`）：

### 3.1 色彩与表面层级（Light / Dark 双主题）

> 浅色主题返工说明：#4304 的暖纸色系（`#F5F2EC` / `#ECE7DE`）在实屏下整体偏棕黄，且将玻璃分档改为实心白块；后续已回调为**冷中性画布 + 局部冷色光池 + 高度玻璃化透明按钮与分档玻璃面**，同时完整保留 #4306 的柔和品牌蓝（`#1E71B3` 家族）与深色模式暖黑曜石基底。

| 角色 Token | Light（冷中性画布 × 透明玻璃） | Dark（暖黑曜石仪器） | 用途与对比度约束 |
|---|---|---|---|
| `--bg` | `#F3F6F9` | `#0B0B0D` | 非白冷中性画布（不整页染蓝，仅在光池处带冷色）；同步写入 `index.html`、`_layouts/default.html`、`manifest.webmanifest` |
| `--air-top` / `--air-side` | `rgba(96,165,250,.18)` / `rgba(56,189,248,.14)` | `rgba(132,174,224,.065)` / `rgba(212,198,176,.032)` | 浅色顶栏后方静态冷蓝/天青光池，避免下方漂移光场逐帧触发顶栏模糊重算 |
| `--aura-1` / `2` / `3` | `rgba(96,165,250,.26)` / `rgba(108,162,252,.20)` / `rgba(56,189,248,.20)` | `rgba(92,164,232,.0)` | 浅色冷蓝/冰蓝/天青浮光（`body::before` 位于 `top: 120px` 下方，桌面细指针 60s `aura-drift` 缓漂，移动与 `prefers-reduced-motion` 静止） |
| `--glint` | `rgba(96,165,250,.18)` | `rgba(255,255,255,.0)` | 浅色开屏首帧掠过 `.hero-deck` 的一次性冷蓝浮光（`glass-glint` 900ms，`prefers-reduced-motion` / `prefers-reduced-transparency` 下隐藏） |
| `--surface-0` | `#F8FAFC` | `#121215` | 浅色冷白（`--glass-topbar` 退化实色、`skip-link` 与高对比实底） |
| `--surface-1` | `#FFFFFF` | `#18181C` | 实色卡片回退与图表画布（`--fill-card`）；与 `--bg` 对比度 ≥ 1.04 |
| `--surface-2` | `#F2F5F8` | `#1F1F25` | 表头吸顶条、次级冷中性分段面 |
| `--surface-3` | `#E9EEF3` | `#27272E` | 嵌套明细井（`--fill-inset`）、表格行悬停态 |
| `--overlay` | `#DFE7EF` | `#303038` | 次级内嵌（`--fill-inset-2`）；全 6 阶相邻对比度 1.037–1.094（≥ 1.02） |
| `--border-subtle` / `--border-strong` | `#D8E0E8` / `#B9C6D3` | `#2A2A32` / `#42424E` | 1px 冷中性发丝线与强调分隔线 |
| `--text-primary` / `secondary` / `tertiary` | `#101821` / `#374554` / `#596878` | `#F2F0EB` / `#B2AFA8` / `#87847E` | 三级文字对比阶梯 1.82 / 1.72（高于门禁 1.50:1），全表面过 AA（4.57–17.88:1） |
| `--accent` / `--accent-strong` / `--accent-ink` | `#1E71B3` / `#155D99` / `#13568F` | `#5CA4E8` / `#3B8AD9` / `#74B4F0` | 柔和品牌蓝（#4306 成果保持不变）：交互链接、当前 tab 指示线、主走势线、数据健康「正常」态 |
| `--accent-soft` / `--focus` | `#E6F1FA` / `#2B82C6` | `#14273C` / `#8AC3F7` | 状态横幅淡蓝底；焦点环全表面 3.29–4.11:1（≥ 3.0:1） |
| `--positive` / `--positive-ink` | `#0B6E4F` / `#085B41` | `#30BF87` / `#3DD097` | 盈利/看多信号（全表面 15% tint 芯片 WCAG AA ≥ 5.65:1） |
| `--negative` / `--negative-ink` | `#A6202B` / `#911B25` | `#F0646E` / `#F78790` | 亏损/硬闸信号（浅色 `--negative` 在四级表面 AA ≥ 5.87:1） |
| `--warning` / `--warning-ink` | `#7D4C00` / `#6F4300` | `#E5A83B` / `#EEBA5B` | 预警/观察态（全表面 AA ≥ 5.79:1） |
| `--neutral` | `#66788D` | `#87847E` | 冷中性类别芯片色 |
| `--viz-1` ~ `--viz-6` | `#1E71B3` `#8A4F9E` `#0D7680` `#B36222` `#5E6AD2` `#5B6470` | `#5CA4E8` `#D480B8` `#3EA895` `#DF9653` `#938AE8` `#7A8494` | 图表分类六色，OKLab 任意两色 ΔE ≥ 0.081 |
| `--glass-topbar` / `--glass-float` | `rgba(248,250,252,.64)` / `#FFFFFF 76%` | `var(--surface-0) 76%` / `var(--surface-1) 76%` | 吸顶顶栏与浮层抽屉/菜单/提示框（真 `backdrop-filter`；浅色无深色外框，以顶缘微光与漫射浮影分离） |
| `--glass-deck` / `--glass-panel` / `--glass-card` / `--glass-thin` | `#FFFFFF 64%` / `60%` / `50%` / `42%` | `var(--surface-1)`（实色不动） | 浅色分档透明玻璃面（零流内 blur，透出冷色光池）；`prefers-reduced-transparency` 回退实色 |
| `--glass-pill` / `--glass-track` / `--glass-lens` | `#FFFFFF 24%` / `rgba(18,33,48,.045)` / `#FFFFFF 46%` | `var(--surface-2) 68%` / `var(--glass-pill)` / `var(--surface-3) 90%` | 浅色无边框光学玻璃控件（`--glass-border: transparent`、`--glass-menu-bg: transparent`、零嵌套 blur）；靠柔和明度差、微影与字重区分选中态 |

### 3.2 字阶、数字与混排纪律

- 严格保留既有 8 阶字号 token（`--fs-display` / `--fs-xxl` / `--fs-xl` / `--fs-lg` / `--fs-md` / `--fs-sm` / `--fs-xs` / `--fs-micro`），全表零裸 `px`。
- **Ramp / Mercury 大数字原则**：`.hero-deck-pnl`、`.ht-total`、`.mkt-ret`、`.pr-now-v`、`.brier-val`、`#riskm .val`、`.expo-stats dd`、`.timing-zone .median`、`.shadow-stat .val` 等 ≥ 19px 关键数值统一改用 `var(--font)` + `font-variant-numeric: tabular-nums lining-nums`，消除等宽大号逗号裂隙。
- **中文不进等宽**：`.hero-deck-sub`、`.ht-legs`、`.hero-rail-v` 等含中文标签的摘要行改用 `var(--font)` + `tabular-nums`，`var(--mono)` 严守纯 ASCII（ticker、日期、数值表列）。

### 3.3 几何、表面与动效纪律

- **锐利报表圆角**：`--radius-sm: 4px`、`--radius: 6px`、`--radius-float: 8px`、`--radius-lg: 8px`（收敛原 16px 臃肿卡片圆角为精密报表几何，同时保留全部 4 个圆角 token）。
- **零流内模糊、零装饰光晕、零重投影**：
  - 删除 `body` 多重径向渐变与 `body::before` 漂移光斑；
  - 删除 `.hero-deck::after` 的 `glass-glint` 扫光、`hero-deck-lead::before` 光晕、悬停径向 `--spot` 跟随；
  - 流内所有 `.card`、`.hero-deck`、`.verdict-deck`、`.overview-strip` 均为实色哑光 `--fill-card` + 1px `--border-subtle` 发丝描边 + 极轻 1px 接触边（`--shadow-card` 收敛为 `0 1px 2px var(--shade-1)`），仅浮层（`.site-menu-panel`、`.dm-drawer`、`.native-equity-tooltip`）保留受 `prefers-reduced-transparency` 保护的模糊材质。
- **节奏契约保持**：桌面端卡片间距 16px（`--space-4`）、分节线上 24px / 下 16px；移动端 12px / 16px / 12px，与 `testCardRhythmIsOneScalePerTier` 完整对齐。

---

## 4. 版式主张与信息层级（6 视图契约与文字收敛）

严守 `docs/design/dashboard-workspace.md` 全部字段去向与 6 个旧 hash（`#hero #drill #risk #market #plan #reflect`），**零删除字段、零新增中文解释散文段**：

1. **Overview (`#hero`) — 首屏一秒回答「总账如何 / 今日何变 / 该动哪张票」**
   - **主账本台（`#hero-deck`）**：左侧光学无衬线大盈亏 + 干净无等宽裂隙的已实现/浮动拆解；右侧升级为 **FT × Stripe 仪器走势图**（移除 14px 塑料内凹框，增加水平细参考网格线 + 常显终点实心读数点 `.hs-end`，悬停无缝切换至十字标尺读数）；中栏「最近场次」配精密零轴 20 日柱尺；底栏 4 列指标以 **FT/Ramp 垂直发丝线** 分隔，取代松散空白格。
   - **今日判定牌（`#verdict-deck`）**：将 `#today-highlights` 从散落灰底药丸块改造为 **Stripe 风格发丝线结构化元数据条**（标签与读数对齐成行），右侧保持零轴异动柱，彻底消除牌底空白；卡片高度紧实。
   - **盘前简报 / 市场快照 / 数据健康 / Gold DCA / 组合账本 / 搜索可见性**：全部去投影、去内嵌厚框，以统一 1px 发丝线纸面呈现，整页连贯成「一张金融大报版面」。
2. **Holdings (`#drill`) — 宽表与热力为主角**
   - 主持仓宽表（`#book-table`）升级为 Ramp/Bloomberg 财务报表质感：哑光 `--surface-2` 表头 + 1px `--border-strong` 底线，首列冻结边界利落，次级投影日与双口径副行降阶为 `--text-tertiary` 紧凑行高，使标的、状态、现价、市值、场次%、盈亏% 跃出纸面；日收益热力格与 `仓位 × 信心` 散点图去装饰降噪。
3. **Risk (`#risk`) / Signals (`#market`) / Plan (`#plan`) / Reflect (`#reflect`)**
   - 所有 ECharts 图表（`dashboard.charts.js`）切换为哑光仪器风格（1px 实色边框提示框 + 轻接触阴影，弱化网格线、清晰图例与零轴）。
   - **克制性文字收敛（不丢字段）**：`Reflect` 中 `#decision-audit-card` 的逐笔配对大表（`#timing-events`）收敛至 `<details class="fold-inline">`（保留外层 HKD/USD 中位数、配对 CI 与分位分布常显，一键展开完整逐笔明细）；`Signals` 板块全景与同行背离采用紧凑发丝线分隔，去除多余灰底嵌套。

---

## 5. 回滚锚点

本设计改动严格收敛于 `site/` 静态资源与本设计文档，不触碰数据生产者、账本、排程与对外投递。如需回滚至 #4297 基线，仅需对合并 commit 执行单条 `git revert` 推送 `master`（Pages 自动重建部署）。
