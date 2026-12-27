# Dashboard CSS 规范 v1

## 2. 设计规范（唯一实施依据）

> 下文“现存”和数量指规范制定时的审查基线，验收以当前源码、计算样式和门禁为准。
> 分段轨道用于互斥选项。独立筛选按 R-64 处理，浮层菜单按 R-117 处理，敞口图的比例色段按 R-75 处理。
> 编号规则 `R-xx`。每条含 **规则 / 取值 / 适用 / 禁用 / 验证**。
> 验证列中 `GATE(C-xx)` 指新增门禁（清单见 §8），`EXIST` 指现有门禁已覆盖。
> **任何实现偏离本规范，须先改本规范，不得在组件里就地定值。**

### 2.0 真源与层级（R-01…R-05）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-01 | token 分三层且只允许向下引用 | primitive → semantic → component | 全部 CSS | 组件层反向定义 primitive；JS 里新增颜色 | GATE(C-01) |
| R-02 | 组件规则禁止颜色字面量 | 只能 `var(--token)` | dashboard.css 组件段、index.html、全部 dashboard.*.js | `#hex`、`rgb()`、`rgba()`（data: URI 除外） | EXIST `test_a_colour_is_written_once_in_the_palette_and_named_everywhere_else`；现存 `.muted.asof-faded{color:#263848}` 属违规（V-01），白名单必须为空 |
| R-03 | 同一语义角色有且只有一个 token | 见 §2.1–§2.6 | 全部 | 同一角色出现两个 token（如 `--card-border` 与 `--glass-border` 都表示卡外框） | GATE(C-02) |
| R-04 | 规范文本与 CSS token 数值必须一致，规范是唯一真源 | 本文件 §2 取值为准 | `docs/design/` | 其它文档再写一套数值 | GATE(C-03)：CI 解析规范表格中的 token 值并与 `:root` 比对 |
| R-05 | 一处改动必须同时改：CSS token → 组件 → 门禁 → 本规范 | — | 所有设计改动 | 只改组件不改 token | 评审流程 |

### 2.1 色彩与语义（R-10…R-18）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-10 | **状态色固定绑定**：涨/盈利/通过/健康 = `--positive`；跌/亏损/破闸/失败 = `--negative`；需关注/软限/陈旧 = `--warning`；无结论/未知 = `--neutral` | 深 `#55D6A4`/`#F27C8C`/`#F2C06A`/`#9AAFC7`；浅 `#076F4E`/`#B0213C`/`#805000`/`#526882` | 全站 | 用状态色表示类别、市场、作者、强调 | EXIST `test_status_colours_have_one_name_each` |
| R-11 | 状态色三种用法各一 token | `--positive`（图形/线/柱）、`--positive-ink`（tint 底上的文字）、`--positive-display`（唯一 headline 数字） | 同上 | display 色用在 `--fs-xxl` 以下 | GATE(C-04) |
| R-12 | **类别色**只能 `--accent`（当前项）或 `--neutral`（其它类别） | 见 §2.9 | 市场、板块、来源、作者、标签族 | 用 `--viz-2` 紫、`--warning` 琥珀、`--positive` 给类别上色 | GATE(C-05) |
| R-13 | **取消第二强调色**：HK 市场不再用紫色 | HK = `--text-secondary` 文字 + 字面 HK；US = `--accent` | `.ticker.region-hk`、`.mkt-card[data-mkt=hk]`、`.hero-rail-cell[data-market=hk]`、`.overview-strip-cell` | 任何「紫色 = 港股」的用法 | GATE(C-06) |
| R-14 | tint 阶梯只有四档 | `--tint-wash` 7%（整行）、`--tint-soft` 15%（badge 底）、`--tint-strong` 35%（无字色块/条）、`--tint-edge` 40%（同色描边） | 徽章、条、行底 | 自造百分比 | EXIST `test_status_tints_come_off_the_tint_scale` |
| R-15 | 徽章文字必须用同色 `-ink` 步 | 例：`background: color-mix(in srgb, var(--negative) var(--tint-soft), transparent); color: var(--negative-ink)` | 全部徽章 | 徽章文字用 `--negative` 本体 | EXIST `test_every_tinted_chip_meets_aa_on_every_surface_in_both_themes` |
| R-16 | 文字三级阶梯，不用 opacity 弱化 | `--text-primary`/`--text-secondary`/`--text-tertiary` | 全部文字 | `opacity:.6`、`color:#999` | EXIST `test_no_markup_dims_text_with_inline_opacity` |
| R-17 | 颜色不得是唯一信息载体 | 状态点 + 文字/符号；带符号数字保留 +/- | 全部 | 只靠红绿区分 | GATE(C-07) |
| R-18 | 图表色板固定 6+1，仅在图内 | `--viz-1..6`、`--viz-warm` | ECharts/canvas | 在图外使用 viz 色 | EXIST `test_chart_colours_come_from_the_palette_too`、`test_chart_series_colours_stay_apart` |

### 2.2 背景、层级与玻璃（R-20…R-27）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-20 | 六页共用通透画布 --bg（深 #0B0F15、浅 #F5F6F8），站点菜单保留原色。沿用 books.svg 的斜向光与蓝调径向光：浅色用两道白光（`--canvas-band` 85% 的 132° 斜带、`--book-light` 78% 的径向光）扫过纸面，纸色不动、光更亮，读出来是光不是白上加白；斜带 60→300→520px、径向光 70%×58%，比原来更宽更柔。首组 1px 蓝绿渐隐线跟随各页光心。悬停或键盘聚焦页签时细线提亮并向光心收拢，减少动态效果时仅提亮。仅 Overview 另有锚定 .hero-deck-pnl 的焦点光 | body 双层静态不重复，高度 720–1120px；降低透明度、增强对比、强制色及打印回退纯底、普通细线；浅色纸面不得再深——accent 墨色在纸面上只剩 1% 余量，纸面亮度低于 L .909 就跌破 5:1 | Dashboard 六页 | 整块底色、阴影块、点阵、画布动画或随涨跌变色、按页面覆盖语义色、浅色画布再加彩（G-2/G-4 的彩度预算只够数据墨） | dashboard_engines.cjs G-1…G-7（见下） |
| R-21 | **内容面不透明兼容别名**：主阅读块已按 R-26/R-70 推平为透明画布；历史 `--glass-panel`、`--glass-card`、`--glass-deck`、`--glass-thin`、`--glass-verdict` 保留为不透明 `= --surface-1` 兼容别名（现仅 `--glass-panel` 用于 `.brand-mark` 回退） | 深 `#131C2B`、浅 `#FAFCFF` | 兼容别名 / `.brand-mark` 回退（不再用于主内容卡） | 内容面 token 退回半透明透叠 | GATE(C-08)：内容面 token 解析后 alpha = 1 |
| R-22 | **真玻璃只有三处**（唯一允许 backdrop-filter 的表面） | ① 顶栏 `--glass-topbar` + `blur(10px) saturate(160%)`；② 全部浮层（`.site-menu-panel` / `.cw-popover` / `.cw-spark-tip` / `.native-equity-tooltip` / `.risk-dd-tooltip` / `.cw-cmdk` / `.cw-toast`）对齐顶栏站点菜单范本 `--glass-topbar` + 右上角 `--glass-lens` 渐隐高光 + `blur(10px) saturate(140%)` + `1px --border-strong`；③ 侧边抽屉 `.cw-drawer` `--glass-float` + `blur(10px) saturate(135%)` + `1px --border-strong` | 仅上列 | 卡片、表格行、列表行、抽屉内卡片 | EXIST `tests/dashboard_effects.json` + GATE(C-09) |
| R-23 | 表面阶梯固定 6 阶 + 3 个角色填充 | `--bg` → `--surface-0` → `--surface-1` → `--surface-2` → `--surface-3` → `--overlay`；`--fill-card`=`--surface-1`、`--fill-inset`=`--surface-0`、`--fill-inset-2` | 全部 | 任意颜色凑一个层级 | EXIST `test_every_surface_step_is_a_step_a_reader_can_see` |
| R-24 | **纸面内块透明化与同屏底色上限**：① 静态阅读子块（`.inset-block` / `.mover-card` / `.anomaly` / `.sector-block` / `.risk-alert` / `.mkt-card` / `.hl-chip` / `.market-cell` / `.hero-rail summary` / `.hero-rail-cell`）与统计/筛选卡（`.macro-pill` / `.add-chip`）随主纸面透明拍平，以单条 1px `--border-subtle` 发丝线与留白分层；② 非粘性表头透明，粘性表头（`thead th`）用画布同色 `--bg` 遮挡滚动行并配 1px `--border-subtle` 底线（不画整行灰带）；③ `--fill-inset-2` 仅限功能性轨道槽（`.mkt-bar` 无描边、`.hl-mv-bar`）、`n/a` 格、sparkline 面积与骨架占位；④ **同屏实底色块上限 ≤ 3 处**（顶层光照色域计入总数，不含小徽章/状态标签与功能进度槽）；分段控件 `.seg` 与分页点 `.deck-dots` 不再套 `--fill-inset` 胶囊轨道（按 R-63 透明无框） | 见左 | 全站纸面内块、表头与统计/筛选卡 | 静态阅读子块/摘要带/行块叠 `--fill-inset-2` 或无语义灰底；表头画整行灰带；同一屏色域与实底色块合计超过 3 处；轨道槽同时叠底色与描边（C-51）；分段/分页控件套无语义底色轨道 | EXIST `test_a_block_inside_a_card_names_its_role_not_a_grey` + GATE(C-51) |
| R-25 | **在用阴影阶梯**（`--elev-1` / `--elev-2` 已随 R-26 退役，`--btn-shadow` 按按钮克制化收敛为 `none`，`--shadow-topbar` 按 R-120 退役：顶栏仅保留 1px `--border-subtle` 底发丝线、`box-shadow: none`） | `--shadow-card`（none）、`--shadow-float`（仅真浮层/抽屉/吐司）、`--btn-shadow`（none） | 见左 | 内容块、顶栏、按钮、输入框或分页点引入无层级理由的投影或按压内描边闪烁 | GATE(C-10/C-11) |
| R-26 | **全站无阴影透明纸面**：主阅读块不套外卡框、不使用 `--elev-1/2` 抬升阴影 | 透明画布（`background: transparent`、`border-radius: 0`、`box-shadow: none`），续块以单条 1px `--border-subtle` 发丝线分隔 | 六页（Overview 及 Holdings/Risk/Signals/Plan/Reflect） | 任何内容块使用 `--elev-1/2` 投影或外卡框 | GATE(C-11) |
| R-27 | **2px 渐隐左轨**（`::before`，`width: 2px`、`--rail-accent` / `--rail-negative`）仅用于主阅读纸面锚定 | Overview `.hero-deck`、`.verdict-deck .deck-card`（硬闸用 `--rail-negative`），以及其余五页首块 `.book-group` / `.section-group` | 六页主纸面首块与 Overview 判定牌 | Risk `#guardrail-list .risk-alert.is-elev` 等普通行/列表项用侧边色条表达状态 | GATE(C-12)（现有 `test_no_block_carries_its_state_on_a_side_stripe` 需扩面） |

#### 面板首屏排版例外

- R-20 保留站点基础令牌，面板单独用珍珠灰与石墨底，光影跨栏自然衰减，正文分组仅用字阶、留白与细线。浅色正文主、次墨色为 #171D26、#38485B，分隔线深 #2B3542、浅 #D8DDE4。首屏色相跨度、AA、透明度与回退仍按 G-1 至 G-7 验收。
- R-27 / R-70 首组左轨收为 72px，增一条内缩 1px 页首线，标出阅读起点。只画两条相互断开的线，续组不加装饰，不引入卡框或投影。
- R-45 桌面 ≥1024px 的持仓、仓位限制、信号矩阵、今日计划、回报首题借用 21px/700，代价为多占约 10px。窄屏仍用 17px，CI 核标题裁切与首屏起点。
- R-76 总盈亏保留单色面积图，增加渐变起止差、淡化底墨。末值双圈仅定位数据点，不给容器加阴影。

#### R-20 / R-24 画布验收

逐页保留排版，隐去正文和控件，保留数字背光。按主题读取计算色和实际合成像素。

- G-1 六页光心位置各异，共用两层画布光。Overview 另有锚定主数的焦点光。
- G-2 合成色相最小覆盖弧 ≤60°。底色 RGB 极差浅 3、深 10，记录绝对峰值，新增彩度（极差超过底色的部分）浅 ≤8、深 ≤12。
- G-3 浅色最低相对亮度 ≥ 底色相对亮度。
- G-4 新增彩度 >4/255 计有彩，首屏 ≤35%，每个 64×64 网格（含边缘余块）≤55%。
- G-5 八种正文色与最不利合成底的对比度浅 ≥5.0，深 ≥5.18（AA 余量 ≥15%）。
- G-6 同屏顶层渐变层和实底块合计 ≤3，底纸本身不计。
- G-7 同色通透光影。今日盈亏、持仓表体、风控列表、信号表体、计划列表和回顾主 KPI 必须透明，无背景图、无投影，不得用整块灰底、彩底或阴影块承载正文。首组仅用 1px 渐隐高光，不加玻璃卡片填色。

### 2.3 描边与圆角（R-30…R-34）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-30 | **发丝线只有 3 档** | `--card-border`（卡外框）、`--border-subtle`（同级分隔）、`--border-strong`（控件/引用块描边） | 全部 1px 线 | `--glass-border`、`--glass-border-hover`、`--glass-border-strong`、`--line-1`、`--line-2`、`--control-border`、`--field-border`、`--border`（别名）作为独立描边色 | GATE(C-13)：这 8 个 token 须合并/删除，1px 描边只能取 3 值 |
| R-31 | 描边与阴影互斥 | 一个元素要么有 1px 描边、要么有阴影、要么皆无 | 全部 | 描边 + 投影 + 内高光三者叠加 | GATE(C-14) |
| R-32 | 内高光只用于控件与浮层 | `--elev-inset` | 按钮、分段控件、浮层 | 内容卡 | GATE(C-14) |
| R-33 | 焦点环唯一 | `--focus-ring` = `2px solid var(--focus)`，offset 2px；裁切容器内可用 -2px | 全部可聚焦元素 | 组件自绘 outline | EXIST `test_one_focus_ring` |
| R-34 | 圆角阶梯固定 4 级 + 2 例外 | `--radius-sm` 6（chip/inset/徽章/分段与筛选按钮 hover 态）、`--radius` 10（按钮/输入/浮层面板）、`--radius-lg` 14（卡片）、`--radius-float` 12（浮层）；例外：999px（仅用于进度条/比例轨与既有静态语义胶囊，不再用于交互分段/筛选按钮）、圆点 50% | 全部 | 0/1/2/3/4/5px 等离阶圆角；对 `.seg-btn`/`.filter-tab`/`.dm-actionbar` 套 999px 胶囊框选 | EXIST `test_container_corners_come_off_the_corner_scale` + GATE(C-15) |

### 2.4 字体与字号（R-40…R-46）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-40 | 字阶固定 7 级且每级唯一 | `--fs-display` clamp(38px,3.2vw,56px)（≤369px 的 Overview 总盈亏用 clamp(24px,20vw - 36px,38px) 避让站点菜单） / `--fs-xxl` 24px / `--fs-xl` 21px / `--fs-lg` 17px / `--fs-md` 14px / `--fs-sm` 13px / `--fs-xs` 12px | 全部 | 同 token 指向两个概念；出现第 8 级 | EXIST `test_every_font_size_is_a_step_of_the_type_scale` + GATE(C-16) |
| R-41 | `--fs-micro` 废弃，全部并入 `--fs-xs` | 现 81 处使用 | 全部 | 新增 `--fs-micro` 用法 | GATE(C-17) |
| R-42 | 禁止裸 px 字号与 em 相对字号 | 只用 `--fs-*` | 全部 | `.94em`（现存 `.overview-status .sb-n`）、`13.5px` 等 | GATE(C-18) |
| R-43 | 中文不进等宽 | `--mono` 只用于纯 ASCII（ticker、日期、纯数字列）；含中文的行用 `--font` + tabular-nums | 全部 | `--mono` + 中文 | GATE(C-19) |
| R-44 | ≥19px 的数字用 `--font` + `tabular-nums lining-nums` | 见左 | hero 数字、KPI 数字 | 大号数字用 `--mono` | 评审 |
| R-45 | **标题层级固定 4 档** | ① 页标题 H2 `--fs-xl`（21px/700）；② 卡片/区块头 H3 `--fs-lg`（17px/600/1.4）；③ 子块小标题 H4 / `.sub-block-head` `--fs-md`（14px/600/1.4）；④ 表头 `thead th` `--fs-xs`（12px/600） | 全部 | 同一语义层级跨页出现不同字号/字重/行高（如 `.add-campaign-leg h4` 用 12px/700/mono） | GATE(C-20/C-53) |
| R-46 | 禁止 `text-transform: uppercase` | 标签按原文大小写 | 全部 | 任何大写化 | EXIST `test_no_label_is_uppercased` |
| R-47 | **行高倍率严格收敛为 3 档**（仅大号显示数字 `--fs-xl`/`--fs-xxl`/`--fs-display` ≥21px 允许 `1`–`1.2` 例外） | `--lh-tight` 1.3（紧凑表格/副文/微标签）、`--lh-heading` 1.4（标题/按钮/小标题/控件默认）、`--lh-body` 1.5（正文/说明/浮层） | 全部文本与控件 | 除显示数字（≥21px）例外外，在 CSS 中引入任何其它行高倍率（含 `1`/`1.1`/`1.15`/`1.2`/`1.25`/`1.32`/`1.35`/`1.45`/`1.55`/`1.6`/`1.65`）、任何 `px` 行高、`var(--btn-h-*)` 行高或 `normal` | GATE(C-53) |

### 2.5 间距、节奏与信息结构（R-50…R-59）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-50 | 间距阶梯唯一 4px 基准 | `--space-1` 4 / `-2` 8 / `-3` 12 / `-4` 16 / `-5` 24 / `-6` 32 | 全部 margin/padding/gap | 2/3/5/6/7/10/14px 裸值（现存 gap：6px×24、5px×12、2px×11、10px×8、3px×3、7px×3） | GATE(C-21) |
| R-51 | 卡内块间距 `--space-3`；卡间距 `--space-3`(≤1023px)/`--space-4`；分节线上 `--space-5` | 见左 | 全部 | 每页各定一套 | EXIST 布局契约测试 |
| R-52 | 触控命中区 44px 且占用真实布局 | `--btn-h-touch` 44px，coarse/≤1023px 生效 | 全部可点元素 | 用 `::after` 假扩展到别的元素上 | EXIST `test_every_control_a_finger_can_reach_can_also_be_pressed` |
| R-53 | 44px 的写法统一为 `var(--btn-h-touch)` | 禁裸 `44px` | 全部 | 12 条规则写裸 44px | GATE(C-22) |
| R-54 | **表格对齐按 `.num`/`.txt` 类一对一驱动**：数值列（`th.num`/`td.num`）右对齐 + 等宽数字栅格，文本列（`th.txt`/`td.txt` 及默认）左对齐；窄屏卡片化同步 `th` 对齐 | `font-variant-numeric: tabular-nums`、`.num` `text-align: right`、`.txt` `text-align: left` | 全部表格/图表数值 | 靠 `:nth-child(2)` 猜文本列导致表头与数据对齐反向；卡片化只改 `td` 不改 `th` | GATE(C-53) |
| R-55 | 一张表内行高统一 | 同一张表一种行高（桌面 Holdings 44px、移动端持仓卡片 76px、Signals 36px 各自内部统一即可） | 表格/卡片 | 同表混用 36/50/52/62px | GATE(C-23) |
| R-56 | **桌面持仓表填满卡片，卡内块右缘同一栅格**：持仓表 `width:100%` 填满卡片内容宽，`table-layout:fixed`，各列宽度按比例分配；表头背景与表格同宽；表、工具行、热力图与其它卡内块的右缘必须落在同一条栅格上；不得横向溢出 | `#book-table` `width:100%` + colgroup 百分比；`table-layout:fixed` | 桌面持仓表（≥901px） | 表只占半张卡、右侧大片死区；表比卡内其它块窄/宽；表头比内容宽；横向溢出卡片 | GATE(C-39) |
| R-57 | **表头与列内容一致 + 排序激活态仅用字色/字重与箭头**：表头文字必须能自解释该列全部内容；一列装多种口径必须拆列或改表头写明口径；数值列表头文字右缘与该列内容右缘差 ≤ 1px（表头与单元格共用 padding/text-align，排序图标不得把文字推离右缘）；排序激活态仅在内层 `span.sort-lbl` 上以透明底 + `--selected-ink` 600 + 排序箭头表达（废止 `--glass-lens` 底色块），不得铺满整列 `.sort-btn` | 见左 | 全部表格 | 表头写 A 列里装 A+B；表头/数据右缘系统性错位；排序箭头挤占标签对位；整列或局部蓝色底色高亮块 | GATE(C-40/C-53) |
| R-58 | **窄档字段保留清单**：≤900px 持仓视图必须保留 标的 / 状态 / 现价 / 市值 / 当日涨跌 / 累计盈亏（含金额）；字段可换行或改为卡片排布，不得整列删除；可见状态短名，完整状态结论留在 title/aria/抽屉；金额不得只在 title/aria；同档行高统一 | 移动端持仓卡片；固定行高（76px） | ≤900px 持仓 | 删掉市值列；只有百分比没有金额；金额只在 title/aria；同行两种行高 | GATE(C-41) |
| R-59 | **空位处置与瞬时浮层**：任何可见容器被清空时三选一——保留结构化短值 / 合并到相邻元素 / 移除该容器并重排；禁止把口径或操作说明搬进 title 后删除承载元素。瞬时浮层（筛选/菜单）不得撑开文档流或重排页面，宽度按内容收敛，锚定触发器，桌面与窄屏同一形态，不得使用底部 sheet（见 R-117） | 见左；口径/操作说明可见或直接可触达 | 全部视图 | 允许容器留空；信息只挂在不渲染元素的 title 上；菜单展开把整页推下；窄屏改底部 sheet | GATE(C-42) |
### 2.6 控件规范（R-60…R-70）

> 高度阶梯唯一来源：**sm 26 / md 30 / lg 34 / touch 44**（`--btn-h-sm/md/lg/touch`）。

| ID | 角色 | 规范 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-60 | **按钮三型与四态（先定规范再改 CSS，以顶栏 `summary.site-menu-btn` 为克制基准）**：① **`.btn--primary`**（每视图最多 1 个）：`background: var(--btn-bg-1)`（`--accent-soft`）+ `border-color: var(--btn-border-1)`（深色 `color-mix(in srgb, var(--accent) var(--tint-edge), transparent)` / 浅色 `var(--selected-border)`，确保浅色主题下主操作边界对比度 ≥ 3:1 不溶入画布）+ `color: var(--btn-ink-1)`（`--accent-ink`）+ `box-shadow: none`；hover 为 `--btn-bg-1-hover` + `border-color: var(--selected-border)`；press 为 `color-mix(in srgb, var(--accent) 14%, var(--accent-soft))`（60ms）。② **`.btn--secondary`**：透明静止底 + 1px `--border-subtle` 细边 + `--text-secondary` + 无阴影；hover 透明底 + `--border-strong` + `--text-primary`（不用灰/蓝水洗）；press 为 `--btn-press-bg`（60ms）。③ **`.btn--ghost`**：透明无框 + `--text-secondary`；hover 透明底 + `--text-primary` + 2px `--border-strong` 底部指示线（纯图标 `.btn--icon.btn--ghost` 用 `1px --border-strong` 边框环；已激活 tab/分段/筛选保留 2px `--selected-border` 基线），**禁止用 `--glass-track` 5% 水洗做按钮 hover**，`--glass-track` 仅保留给进度/加载轨道；press 为 `--btn-press-bg`（60ms）。④ **`:disabled`**：`--btn-disabled-bg: transparent` + `--btn-disabled-border: transparent`（`.btn--secondary:disabled` 保留 `1px --border-subtle`）+ `--btn-disabled-ink: var(--text-tertiary)` + `opacity: 1` | 高 30（sm 26 / lg 34）；圆角 `--radius` 10；左右内边距 `--btn-pad-x` 6；按压仅做 `60ms`（`--duration-press`）小幅底色/明度反馈，不做整块 `scale()` 缩放与内描边闪烁 | 全部 button（`.btn--primary` / `.btn--secondary` / `.btn--ghost` / `.btn--danger`） | 第四种形态（自造灰底/强描边/阴影组合）；浅色 `.btn--primary` 无描边溶入画布；按钮 hover 使用 `--glass-track` 水洗；静止态无理由灰块；`:active` 整块缩放或 `inset` 框线闪烁 | EXIST `test_dashboard_control_hierarchy` + GATE(C-24) |
| R-61 | 每视图最多 1 个 primary | Overview 的「查看计划」是唯一 primary | 六页 | 同页两个同权重填充按钮 | GATE(C-25) |
| R-62 | **卡片不是按钮**：可点击统计单元（如 `.add-chip`、`.macro-pill`）随主纸面采用透明底 + 单边 1px `--border-subtle` 发丝线与无阴影排版层级，且不带 `.btn` 语义 | 见左 | 卡片式统计控件 | 76px 元素当按钮（无 44px 命中语义）；用实底灰块切碎统计栏 | GATE(C-26) |
| R-63 | **分段/切换控件统一无框基线范式（废止胶囊轨道与 `--glass-lens` 框选）**：统一收敛为 `.seg` / `.seg-btn`（及 `.dm-actionbar`、`.deck-dots`）——容器完全透明无轨道无圆角（`background: transparent; border: 0; border-radius: 0; padding: 0`）；选项默认无框无底（`--radius-sm` 6px 仅用于 hover/press/focus），选中态采用透明底 + `--selected-ink` 600 + 2px `--selected-border` 底部指示线（与顶栏 tab 下划线同源）；**外层板块切换**（Reflect `.review-switch`）以全宽 `1px solid var(--border-subtle)` 底轨 + `--fs-md`（14px）+ 贴轨 100% 2px 指示线表达高一级层级，**内层子切换与行内选项切换**（`#traces-sub-switch`、日度/周度、市场/分类/反方/横期、`#book-view-seg`、`#tape-view-seg`、`#gold-calc-seg`）无底轨且用 `--fs-sm`（13px）+ 短基线指示（`#traces-sub-switch` 未选中降阶 `--text-tertiary`），清晰区分层级 | 桌面高 30（外层 `.review-switch` 34）、触控/窄屏 44（行内 `.seg-btn` 用 `border-block` 透明热区 + `background-clip/origin: padding-box` 保持 30px 视觉芯，且选中态不得用 `background:` 简写重置 clip）；`.selection-slide` 仅滑移 2px 指示线 | 全部视图切换、分段开关、热力日期排序 `.bh-col-btn` 与分页点 `.deck-dots` | `--fill-inset` 胶囊轨道、`999px` 按钮圆角、`--glass-lens`/`--accent-soft` 选中色块、外层与内层同形堆叠、用 `background:` 简写破坏 `background-clip: padding-box` | GATE(C-27) |
| R-64 | **筛选控件同源无框基线范式**：`.filter-tab`（Risk 预警等级、Reflect 基准开关与标的筛选、Decimap 标的筛选、Briefs 年份筛选）与 `.seg-btn` 共享同一克制状态范式——**无轨道容器、无 `999px` 胶囊、无 `--glass-lens` 选中色块**；默认透明无框（`--radius-sm` 6px），选中态透明底 + `--selected-ink` 600 + 2px `--selected-border` 底部指示线，`.n` 与标签同字号且对比度达 AA；Holdings 卡片头仍按断点互斥（桌面 ≥1024px `#book-view-seg`、窄屏 ≤1023px 单个浮层 `#book-view`，浮层形态按 R-117/R-118）；展开态折叠触发器（`.dbt-more`/`.pt-fold`/`.fold-inline`/`.fold-note`）与 KPI 筛选卡（`.add-chip`）同样废止 `--glass-lens` 整块填色 | 视觉高 30 + 命中 44（`border-block` 透明热区 + `padding-box` clip/origin）；字号 `--fs-sm`（`.n` 同级）；圆角 `--radius-sm`（6px）；跨 Dashboard 与 Briefs 一致 | 全部 `.filter-tab`（含 Briefs 年份筛选）、展开态折叠触发器与 `.add-chip` 选中态 | 轨道底色/圆角/内边距、`btn--pill`/`999px` 胶囊形、`--glass-lens` 整块选中底、Holdings 缩回筛选 chip 行 | GATE(C-28) |
| R-65 | **静态标签（chip/tag/badge）唯一形态**：`--radius-sm` 6、无描边、底 `--tint-soft`、字 `-ink`、字号 `--fs-xs`、高 20–24 | `.infl-chip`、`.infl-tag`、`.infl-who`、`.tier`、`.outcome`、`.mkt-chip`、`.risk-age`、`.tr-chip`、`.dbt-lbl`、`.bear-lbl` 归一 | 全部标签 | 6 种圆角（0/3/4/6/10/999）并存 | GATE(C-29) |
| R-66 | 状态点唯一形态 | 直径 7 实心；**仅「限位突破」用 7px 环**；禁止 18px 大点（现存 `.risk-alert.is-elev .icon` 18px 与 7px 混用） | 全部状态标记 | 实心 7px / 实心 18px / 18px 环 三形态并存 | GATE(C-30) |
| R-67 | 表单控件 | 高 30、圆角 10、底 `--field-bg`、描边 `--border-strong`、focus `--focus-ring` | 全部 input/select | 描边用 `--control-border`（与按钮描边不同色） | EXIST `test_native_controls_audit_contracts` + R-30 |
| R-68 | 表格 | 表头 `--fs-xs`/`--text-secondary`/600，非粘性表头透明、粘性表头底 `--bg`（与画布同色、无灰带）、表头底线 1px `--border-subtle`、行分隔 1px `--border-subtle`、数值右对齐等宽 | 全部表格 | 同页表头两种样式；整行灰底表头带；表头底线用 `--border-strong` 压过行线 | 评审 + GATE(C-31) |
| R-69 | 顶部视图 tab 与顶栏两行栅格 | 文字 + 2px 下划线 `--accent`（或 `--accent-ink` 文字 + 下划线），高 30，触控 44；≥1280px 与 ≤1279px 统一采用两行栅格（`.topbar-row` 第 1 行、`.tabs` 第 2 行），共享 `padding-inline: max(var(--gutter), env(safe-area-inset-*))` 使切换条首项与品牌/正文左缘齐平，顶栏站点菜单范本保持不变 | `.topbar` / `.tabs .tab-btn` | 玻璃透镜 + 内阴影 + 底部色带三种信号叠加；≥1280px 用硬编码 `margin-left: 320px` 将 `.tabs` 与 `.topbar-row` 叠在同一行导致左缘错位与右侧大片空档 | GATE(C-32) |
| R-70 | 主阅读纸面容器 | 透明画布（`background: transparent`）、无外卡框、圆角 0、内距 `--space-5` `--card-inset`、**无阴影**；顶层续块用单条 1px `--border-subtle` 发丝线分隔，首块用 2px 渐隐左轨锚定（R-26/R-27/R-120） | 全部 `.card`、`.section-group`、`.book-group` | 套外卡框、叠加投影或卡套卡 | EXIST `test_nothing_rounded_is_painted_the_colour_of_the_card_it_sits_on` + GATE(C-33/C-51) |

### 2.7 图表（R-75…R-81）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-75 | 系列色取用顺序固定 | `--viz-1`→`--viz-6` 按系列序号取；状态系列用 `--positive/--negative`；唯一对比线用 `--viz-warm` | 全部图表 | 按「好看」临时取色 | EXIST `test_chart_colours_come_from_the_palette_too` |
| R-76 | **禁止多色渐变填充** | 单一序列 = 单一纯色；面积图渐变最多 1 档且与 `--viz-N` 同色 | 图表 | Risk「敞口与集中度」的粉→蓝渐变、恢复尺粉→绿渐变 | GATE(C-34) |
| R-77 | 网格/零轴/图例 | 网格 1px `--border-subtle`；零轴 1px `--border-subtle`；图例 `--fs-xs` `--text-tertiary` | 图表 | 3px 或双层网格 | 评审 |
| R-78 | 图表色必须经 `getCSS()` 读取 | 见 R-18 | `dashboard.charts.js` | 硬编码 hex（现状 0 处，保持） | EXIST |
| R-79 | 热力图 | `--heat-up`/`--heat-down` + `--dm-mix-pos/neg`；格内数字用文字色阶梯 | 热力网格 | 深色页用与语义色不同调的暗红暗绿块 | EXIST `test_heatmap_direction_colors_follow_theme_tokens` |
| R-80 | 图表画布与卡片同面 | 图表底 = `--surface-1`，不额外加框 | 全部图表 | 图表外再套 inset 块 | 评审 |
| R-81 | **微型走势线（sparkline）可读性**：面积必须贴折线闭合到折线最低点下方 1px（不得写死到底边）；全等值序列不画面积、只画水平线并在 aria/tooltip 标明无变化；面积填充对比度 ≥3:1 或改用 `--fill-inset-2`，不得渲染成实心矩形色块 | 见左 | 全部 sparkline | 固定底线面积；等值序列实心矩形；浅色底几乎不可见 | GATE(C-43) |
| R-82 | **同一信息只开一个载体**：状态、涨跌、名称等同一信息不得在同一视觉单元里以两种粒度并排重复（短徽标 + 完整结论小字）；要么让徽标直接写完整结论，要么徽标显示短名并把完整文本留给 title/aria/抽屉 | 见左；Holdings 徽标短名（止损 / 观望 / 数据不足） | 全部卡片/表格 | 「止损 止损/转无杠杆」「数据不足 历史数据不足」并排；短名只出现在 title、徽标无可见文字 | GATE(C-44) |
| R-83 | **窄档时间轴截断必须自带口径且不压列换行**：窄档（≤600px）若隐藏部分时间列，保留的累计列标题必须写实际覆盖窗口（如显示最近 3 个日变化 `-2/-1/最新` → 累计写「4 日」并只按该窗口计算），不得仍写完整窗口「8 日」；数值列右对齐、等宽数字、`white-space: nowrap` 不得换行拆断 `%`，并以单条竖向 `--border-subtle` 发丝线分隔热力格与累计/走势列；某一类走势可视化不得在窄档整体消失而没有替代 | 见左；窄档热力图保留最近 3 个日变化 + `4 日` 累计 + 走势列，零横向溢出与零换行 | 热力图等时间序列 | 显示 3/4 天却标「8 日」；窄档删掉走势线；窄档压列导致 `5 日`/`4 日` 百分比换行拆成两行 | GATE(C-45) |
| R-84 | **热力色阶固定为全量基准**：热力色的满量程与图例按全部持仓计算；筛选/排序只改显示哪些行，不得改变同一颜色代表的强度；图例始终标全量基准 | 见左 | 全部热力图 | 切筛选后色阶重算（±9.0% → ±3.5%） | GATE(C-46) |
| R-85 | **桌面数值单元格不重复表头**：已有表头的桌面表格单元格不写行内标签（市值/当日/累计等）；窄档无表头时保留行内标签，且同一行各字段统一对齐（数值列右对齐）与基线 | 见左 | Holdings 主表 | 桌面列内再写表头词；窄档三个字段右对齐/居中/左对齐混用 | GATE(C-47) |

### 2.8 深浅色映射（R-90…R-92）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-90 | **深浅同构**：两套主题只允许同名 token 取不同值，不允许某 token 只在一套主题存在 | 见 §2.9 | 全部 token | 单主题 token（现存：浅色把 `--glass-*` 覆盖为不透明值，深色却另有 12 个独立玻璃 token） | GATE(C-35)：两套 `:root` token 集合必须相同 |
| R-91 | 语义色在两主题都存在且角色不变 | 见 §2.9 | 全部 | 浅色用不同色相表示同一语义 | EXIST |
| R-92 | `prefers-reduced-transparency` 下玻璃转实色（现有 5810 行区块）保留并扩展到全部玻璃面 | 顶栏/浮层 → `--surface-0`/`--surface-1` + `--border-subtle` | 玻璃面 | 该分支遗漏某个玻璃面 | EXIST `test_every_frosted_surface_turns_solid_under_reduced_transparency` + GATE(C-36) |

### 2.9 深浅色 token 对照表（唯一真源，实施时以本表为准）

| 角色 | 深色 | 浅色 | 备注 |
|---|---|---|---|
| `--bg` | `#060B14` | `#EDF3FB` | 画布 |
| `--surface-0` | `#0D1624` | `#F6F9FE` | 井/表头 |
| `--surface-1` | `#131C2B` | `#FAFCFF` | **卡片唯一底色** |
| `--surface-2` | `#172233` | `#FFFFFF` | 控件底 |
| `--surface-3` | `#1D2B40` | `#E6F0FB` | 嵌套井 |
| `--overlay` | `#24344C` | `#D9E8F6` | 浮层底 |
| `--text-primary` / `-secondary` / `-tertiary` | `#F4F8FF` / `#B9CBE0` / `#8EA2BD` | `#0E2138` / `#344B66` / `#526882` | 三级 |
| `--accent` / `--accent-ink` / `--accent-soft` / `--focus` | `#7CC2FF` / `#D2EBFF` / `#123150` / `#93CEFF` | `#1468C7` / `#0A4283` / `#E1EFFD` / `#1D72D6` | 唯一强调色 |
| `--positive` / `-ink` / `-display` | `#55D6A4` / `#BFFAE5` / `#62E0B2` | `#076F4E` / `#044C37` / `#0C8360` | 语义 |
| `--negative` / `-ink` / `-display` | `#F27C8C` / `#FFD0D6` / `#F27C8C` | `#B0213C` / `#781023` / `#BE2945` | 语义 |
| `--warning` / `-ink` | `#F2C06A` / `#FFE9C2` | `#805000` / `#5C3600` | 语义 |
| `--neutral` | `#9AAFC7` | `#526882` | 类别 |
| `--card-border` | `rgba(156,210,255,.13)` | `rgba(28,88,150,.11)` | 卡外框 |
| `--border-subtle` | `#263A52` | `#D6E4F2` | 分隔线 |
| `--border-strong` | `#3B5879` | `#B4CCE3` | 控件描边 |
| `--glass-topbar` | `rgba(6,11,20,.88)` | `rgba(237,243,251,.92)` | 真玻璃① |
| `--glass-float` | `rgba(18,28,43,.78)` | `rgba(255,255,255,.72)` | 真玻璃② |
| `--viz-1..6` | `#6FB9FF` `#D39BFF` `#4FD4C2` `#F3B26C` `#9C9EFF` `#A5B2C5` | `#1468C7` `#7B45B4` `#0C7C85` `#B3601F` `#5558D8` `#627386` | 仅图内 |
| `--viz-warm` | `#F2C06A` | `#805000` | 唯一对比线（与 `--warning` 同值但不同义，不得互相定义） |

深浅两套必须完全同构（R-90）：上表每个 token 在两套主题都出现且角色相同；`--glass-panel/card/deck/thin/verdict` 在两套主题都 = `--surface-1`。

### 2.10 动效与 reduced-motion（R-100…R-104）

组件光影只落在主操作、盈亏小标签、抽屉标题和有数据的柱条上。表格行悬停时保留内部按钮独立反馈，按压只改变图标尺度或底色。热力格、信号变化条和计划筛选数跟随选中状态，降低透明度或增强对比度时移除装饰光。每日盈亏柱复用曲线滑块的指针、触摸和方向键操作，读数来自相邻账本快照的盈亏差。敞口堆叠段与对应板块同步高亮，按实际排列方向拖动排序，松手后与键盘排序、撤销共用位移过渡。

总盈亏曲线在指针、触摸或方向键选中日期时，就地放大相邻最多七个观测点，按局部极值绘制，保留主图和读屏金额。分项指标从摘要下缘缩放，快速反向操作从当前高度接续。详情抽屉以触发位置的高度为原点展开，分段切换只过渡受控内容。减少动态效果时直接显示最终状态。

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-100 | 时长阶梯（**以代码为准，废弃旧文档的 150/240/400/1600/900**） | `--duration-press` 60 / `--duration-instant` 100 / `--duration-fast` 120 / `--duration-standard` 140 / `--duration-slide` 180 / `--duration-mark` 180 / `--duration-fold` 220 / `--duration-draw` 220 | 全部 | 规则内写裸时长 | EXIST `test_no_transition_or_entrance_invents_its_own_timing` |
| R-101 | 缓动只有 6 种，禁止 `ease-in` 与裸 `ease` | `--ease-out`(默认) / `--ease-in-out` / `--ease-standard`(仅色与透明度) / `--ease-drawer` / `--ease-linear` / `--ease-spring` | 全部 | `transition: all` | EXIST `test_the_motion_scale_is_complete_and_nothing_eases_in` |
| R-102 | `prefers-reduced-motion: reduce` 全局归零 | 现有全局块 `0s !important` 保留 | 全站 | 局部例外 | EXIST |
| R-103 | 数字永不补间；变化用下划线标记（`--duration-mark` 180ms） | 见左 | 全部数值 | 数值滚动动画 | 评审 |
| R-104 | 触摸目标 coarse 指针 44px，fine 指针不强制 | 见左 | 全部控件 | 细指针也强制 44 导致布局稀 | EXIST |
| R-105 | **按压克制反馈（kcn 直指口径）**：按钮、折叠标题与菜单项的 `:active` 只做即时 `60ms`（`--duration-press`）小幅底色/明度反馈（`--btn-press-bg` / `--glass-press`），禁止整块 `transform: scale(...)` 缩放跳动与 `inset` 框线闪烁 | `background-color` + `transition-duration: var(--duration-press)` | 全部 `button` / `summary` / `[role="button"]` / `.site-menu-item` | 整块 `scale()` 按压缩放、高饱和蓝块闪烁（如 `#book-table .sort-btn:active` 整列蓝底） | EXIST `test_every_control_a_finger_can_reach_can_also_be_pressed` + `testEveryControlAnswersAPress` |
| R-106 | **视图切换就地展开（iOS 式）**：桌面页签换页时新面板从被点的页签位置以圆形光圈展开（`clip-path: circle(0 → 150%)`，`--duration-standard` / `--ease-out`），圆心由 JS 写成 `--view-origin-x` / `--view-origin-y`；只画不量——面板几何不变，图表与表格测到的坐标与静止时一致；首屏载入不展开，窄屏继续用横向 scroll-snap 翻页；减少动态效果时直接显示最终状态 | `.dashboard .panel.is-view-zooming { animation: view-iris … }` | 桌面（≥1024px）六页之间的页签切换 | 首屏自动展开、窄屏改展开、用 transform 缩放面板（会改写图表量到的坐标）、浮层或按钮按压用 scale 缩放 | EXIST `test_a_view_switch_zooms_from_the_tab_that_opened_it` + `prefers-reduced-motion` 归零 |

### 2.11 可访问性（R-110…R-116）

| ID | 规则 | 取值 | 验证 |
|---|---|---|---|
| R-110 | 正文对比 ≥ 4.5:1，大字/图形 ≥ 3:1（以实际所处表面计，含 tint 底） | 逐项计算 | EXIST `test_dashboard_contrast.py`（16 条） |
| R-111 | 焦点环唯一、可见、2px + offset 2px | `--focus-ring` | EXIST `test_one_focus_ring` |
| R-112 | 全部可点元素键盘可达可操作，状态用 ARIA 暴露（aria-sort/expanded/pressed/busy） | — | EXIST `test_dashboard_tabs_a11y.py`、`test_dashboard_motion_and_keyboard_contract.py` |
| R-113 | 触控命中 ≥ 44px（coarse / ≤1023px） | `--btn-h-touch` | EXIST |
| R-114 | `prefers-reduced-transparency`：玻璃转实色 | 见 R-92 | EXIST |
| R-115 | 状态不仅靠颜色 | 见 R-17 | GATE(C-07) |
| R-116 | `prefers-reduced-motion` 下所有动效有静态替代表现 | 见 R-102 | EXIST |

### 2.12 什么该统一 / 什么允许按内容差异变化

**必须统一（不允许「按页面不同」）**
1. 所有颜色语义绑定（R-10…R-18）与深浅映射（R-90）；
2. 表面阶梯与玻璃边界（R-20…R-27）；
3. 发丝线 3 档、圆角阶梯、阴影 4 档（R-25、R-30…R-34）；
4. 字阶 7 级与标题层级（R-40…R-46）；
5. 间距阶梯与触控命中（R-50…R-53）；
6. 按钮三型、分段控件、静态标签、状态点、表单、表格、tab 的**形态**（R-60…R-70）；
7. 图表取色与网格/零轴/图例（R-75…R-80）；
8. 动效时长与缓动（R-100…R-104）；
9. 浮层唯一形态、垂直锚定、描边预算、入场动画与卡片头控件（R-117…R-121）。

**允许按内容差异变化（受控）**
1. **密度**：表格行高可 36 / 44 / 50（按信息量），但同一张表内唯一；
2. **图表类型与序列数**：不限制，但取色必须按 R-75 顺序；
3. **是否折叠**：结构可折叠，折叠后形态仍须符合 R-60…R-70；
4. **缺失数据占位**：允许「未知/—」，但占位不得使用状态色；
5. **数值格式与单位**：属数据口径，不属 CSS；
6. **单页 primary 的具体动作**：每视图 1 个（R-61），动作内容可变。

### 2.13 浮层与卡片头控件（R-117…R-121）

| ID | 规则 | 取值 | 适用 | 禁用 | 验证 |
|---|---|---|---|---|---|
| R-117 | **浮层唯一形态（以顶栏站点切换器为范本，kcn 直指口径）**：菜单与全部瞬时浮层统一以顶栏 `details.site-menu`（`summary.site-menu-btn` + `nav.site-menu-panel`）为唯一真源——面板采用 `--glass-topbar` + 右上角 `radial-gradient(ellipse at top right, var(--glass-lens), transparent 68%)` + `backdrop-filter: blur(10px) saturate(140%)` + 1px `--border-strong` + `--radius`（10px）+ `--shadow-float` + `padding: 4px; gap: 0`；选项高 `--btn-h-touch`（44）、`padding: 0 10px`、`--radius-sm`（6px）、15px 图标；桌面与窄屏使用同一形态并锚定触发按钮（顶栏 `top: calc(100% + 8px)`、卡片 `top: calc(100% + 10px)`、右对齐，见 R-119）；不得改为底部 sheet，不加 scrim，不锁页面滚动 | 宽 `max-content`、`min-width: 140px`、`max-width: min(220px, calc(100dvw - 2 * var(--gutter)))`，`max-height: min(60dvh, 380px)`；面板材质/圆角/内距在 root scope 零重复定义（顶栏仅覆盖 `top` 间距），不越视口 | 全部浮层（`.site-menu-panel`、`.cw-popover`、`.cw-spark-tip`、`.native-equity-tooltip`、`.risk-dd-tooltip`、`.cw-cmdk`、`.cw-toast`） | `data-placement="sheet"`、`position:fixed; inset:auto 0 0` 底部吸附、`.cw-select-scrim`/`.site-menu-scrim` 或其它遮罩、滚动锁定、除 R-64/R-118 明确允许的 Holdings 桌面分段/窄屏浮层外只在窄屏换菜单语言、多条硬编码 width、删除或压平顶栏站点菜单范本 | GATE(C-48/C-52) + C-42 |
| R-118 | **卡片头最多一个浮层触发器（对齐顶栏触发器范本）**：未展开触发器采用顶栏 `summary.site-menu-btn` 的克制无框形态（`background: transparent`、`border-color: transparent`、`box-shadow: none`、`--text-secondary`，hover 仅现 `--border-subtle` 细边 + `--text-primary`，不用 `--glass-track` 水洗）+ 12px chevron（展开旋转 180°）；展开态 `--glass-lens` + `--btn-border-hover` + `--accent-ink`；浮层内当前项同样克制——透明底 + `--accent-ink` 600 + 右对齐 accent ✓ + `aria-selected`/`aria-current`；Holdings 卡片头按断点互斥展示——桌面 ≥1024px 使用 `.seg` 分段控件 `#book-view-seg`、窄屏 ≤1023px 使用单一浮层 `#book-view`；仅列排序生效时卡片头可另出现一个 ghost「恢复默认排序」动作，不新增第二个浮层 | 见左；触发器与选项触控命中 44px；`aria-haspopup`/`aria-controls`/`listbox`/`option`/`aria-selected`；桌面 `#book-view-seg` 遵循 R-63 | 全部浮层触发器与卡片头（顶栏站点切换器、Holdings 等） | 同一卡片头并存多套筛选 chip/排序浮层触发器或同时露出桌面分段与窄屏浮层；给静止触发器加不明所以的灰底/强描边/投影；把默认排序伪装成菜单项；打开菜单无选中态 | GATE(C-49) |
| R-119 | **浮层垂直锚定**：顶栏浮层与卡片浮层共用同一垂直锚定规则，`top: calc(100% + 8~10px)`；窄屏顶栏浮层同样 8px 并覆盖 tab 条；禁止用固定像素偏移规避其它层（如 `calc(100% + 52px)`）或 `calc(100dvh - N)` 硬编码高度；`max-height: min(60dvh, 380px)`；JS `alignFloat` 以 visualViewport 兜底 | 间隙 4–12px（顶栏 8px、Holdings 10px），右对齐，不越视口 | 全部浮层菜单（顶栏站点切换器、Holdings 显示范围） | `calc(100% + 52px)`、`calc(100dvh - 102px)`、`position:fixed` 规避、用固定偏移让开 tab 条 | GATE(C-50) |
| R-120 | **描边预算**：同一视觉单元内分隔手段 ≤1 种——线 / 底色 / 阴影三者不叠加；顶栏（`.topbar`）仅用单条 1px `--border-subtle` 底发丝线分隔正文并固定 `box-shadow: none`（已退役 `--shadow-topbar`）；主阅读纸面采用透明画布与单条 1px `--border-subtle` 发丝线分层，不再叠外卡框或阴影；Holdings 子区块不再用顶线强调已有标题；表头底线降为 `--border-subtle`（不得比行线 `--border-strong`）；行线保留 | 见左 | 全部顶栏/阅读块/表格 | 容器同时有 border 与 box-shadow；同一层级叠线与阴影；表头线比行线更深 | GATE(C-51) + C-14/C-33 |
| R-121 | **浮层入场动画**：浮层只播一次纯位移入场（`site-menu-in` / `cw-cmdk-in` / `.cw-popover` `translateY(-4px)→0`）；`details[data-opening]` 的通用入场不作用于 `.site-menu-panel`；只做 opacity + `translateY(-4px)`，禁止 `scale` 缩放导致边缘漂移；`prefers-reduced-motion: reduce` 下 `animation:none`/`transition:none` | 纯位移，`transform-origin: top right` 保留 | 全部浮层（`.site-menu-panel` / `.cw-popover` / `.cw-cmdk`） | 双动画叠加；`scale(.96)`/`scale(.97)` 或其它缩放漂移；reduced-motion 下仍播动画 | EXIST 静态门禁（无 scale、单次动画、reduced-motion 覆盖） |

---

## 8. 新增门禁清单（建议写入 `tests/test_dashboard_css_conformance.py`）

| 编号 | 断言 |
|---|---|
| C-01 | 组件规则、HTML、JS 中不出现颜色字面量（现存 `.muted.asof-faded` 必须先修） |
| C-02 | 每个语义角色只有一个 token（不得有第二个同义 token） |
| C-03 | `docs/design/dashboard-css-spec.md` 中的 token 值与 `:root` 完全一致 |
| C-04 | `--positive-display`/`--negative-display` 只出现在 ≥ `--fs-xxl` 的元素上 |
| C-05 | 类别元素（market/sector/author/source 标签）不得引用状态色或 viz 色 |
| C-06 | 不存在「紫色 = 港股」的映射 |
| C-07 | 状态色元素必须同时带文字或符号（无仅颜色承载） |
| C-08 | 内容面 token 解析后 alpha = 1（不含 `--glass-topbar`/`--glass-float`） |
| C-09 | `backdrop-filter` 只允许出现在顶栏/菜单浮层/抽屉提示三类选择器上 |
| C-10 | `box-shadow` 取值只能来自 {none, `--shadow-card`, `--shadow-float`, `--btn-shadow`} 及允许的焦点环（`--elev-1` / `--elev-2` / `--shadow-topbar` 已移除；`.topbar` 仅用 1px `--border-subtle` 底线且 `box-shadow: none`） |
| C-11 | 全站不存在 `--elev-1`/`--elev-2` 定义或用法，主内容块采用无阴影透明纸面 + 发丝线分隔 |
| C-12 | 2px 渐隐左轨只允许出现在主阅读纸面首块与 Overview 判定牌上，普通行/列表项不得用侧边色条表达状态（扩展现有 `test_no_block_carries_its_state_on_a_side_stripe`） |
| C-13 | 1px 描边只允许 `--card-border`/`--border-subtle`/`--border-strong` 三种取值 |
| C-14 | 同一元素不得同时有描边 + 阴影 + 内高光 |
| C-15 | 圆角取值集合 ⊆ {6,10,12,14,999px,50%,inherit,calc(--radius - 2px)} |
| C-16 | 7 个字号 token 两两不等 |
| C-17 | 不存在 `--fs-micro` 用法 |
| C-18 | 字号只能是 `--fs-*`（无裸 px、无 em） |
| C-19 | `--mono` 元素不含中文字符 |
| C-20 | 同一视觉层级的标题字号跨六页取集合大小 = 1 |
| C-21 | margin/padding/gap 只取 `--space-*` 或 0（允许 calc(var(--space-*))） |
| C-22 | 44px 只以 `var(--btn-h-touch)` 出现 |
| C-23 | 同一张表内行高唯一 |
| C-24 | 按钮类只允许 primary/secondary/ghost 三型组合；`.btn--primary` 声明 `--btn-border-1` 语义描边；按钮 hover 禁止使用 `--glass-track` 水洗 |
| C-25 | 每页 primary 按钮 ≤ 1 |
| C-26 | 高度 > 44px 的可点元素必须是卡片式控件（不得带 `.btn`） |
| C-27 | 分段/切换控件统一无框基线：`.seg` 与 `.deck-dots` 透明无轨道无圆角，`.seg-btn` 无 `btn--pill`/999px 胶囊、选中态透明底 + `--selected-ink` + 2px `--selected-border` 基线（禁 `--glass-lens` 块），外层 `.review-switch` 带底轨 + `--fs-md` 与内层 `.traces-sub-switch`（无底轨 + `--fs-sm`）层级分明 |
| C-28 | 筛选控件跨页一致：视觉高 30px + 命中 ≥44px、圆角 `--radius-sm`（6px，无 `btn--pill`/999px）、字号 `--fs-sm`（`.n` 同级）、选中态透明底 + `--selected-ink` + 2px `--selected-border` 基线（禁 `--glass-lens` 块）、无轨道底色；所有 `.filter-tab` 计算样式（高/视觉高/font-size/圆角）跨页集合大小 = 1 |
| C-29 | 静态标签统一：圆角 `--radius-sm`、无描边、字号 `--fs-xs` |
| C-30 | 状态点直径集合 = {7px}（环变体除外） |
| C-31 | 表头样式跨表唯一 |
| C-32 | 顶部 tab 选中信号唯一（不得同时有透镜 + 内阴影 + 色带）；≥1280px 顶栏采用两行栅格、无硬编码 `margin-left: 320px`，首项与内容左缘对齐 |
| C-33 | 卡片内部不得出现带描边 + 阴影的子卡 |
| C-34 | 图表填充不得使用多色渐变 |
| C-35 | 深浅两套 `:root` token 集合完全相同 |
| C-36 | reduced-transparency 下所有玻璃面转实色 |
| C-37 | 同一角色类（如 `.muted`、`.sub-block`）在六页只允许一种计算样式 |
| C-38 | JS/HTML 内联样式不含 font-size / color / margin / padding / background / border |
| C-39 | 桌面持仓表 `table-layout:fixed`、宽度等于卡片内容宽；表头与表同宽；表与工具行/热力图右缘同栅格；无横向溢出 |
| C-40 | 每列表头文字自解释该列内容；数值列表头文字右缘与数据右缘差 ≤ 1px |
| C-41 | ≤900px 持仓保留标的/状态/现价/市值/当日涨跌/累计盈亏（含金额与可见状态短名；完整结论在 title/aria/抽屉），金额不得只在 title/aria；同档行高唯一 |
| C-42 | 任何可见容器不得留空轨；口径/操作说明不得只挂 title；排序/筛选菜单开合不改变 `.table-wrap` 的 top |
| C-43 | sparkline 面积贴折线闭合、等值序列无面积、填充对比度达标（或 `--fill-inset-2`） |
| C-44 | 同一视觉单元内无状态短标签与完整结论并排重复；徽标可显示短名（止损/观望/数据不足），完整结论在 title/aria/抽屉中之一可见 |
| C-45 | 窄档热力图累计列名与实际显示窗口一致（值按该窗口计算）；窄档仍保留走势表达 |
| C-46 | 热力图色阶按全量持仓计算，筛选前后图例满量程不变 |
| C-47 | 桌面单元格无行内重复标签；窄档保留标签且同行数值列对齐一致 |
| C-48 | 全站 HTML/CSS/JS 不存在 `data-placement="sheet"`、`dataset.placement` 底部 sheet 分支、`.cw-select-scrim` 等底部 sheet/scrim 实现；浮层不锁滚动 |
| C-49 | 同一 `.card-head` 最多 1 个 `.site-menu` 浮层触发器；Holdings 卡片头在桌面 ≥1024px 使用分段控件 `#book-view-seg`、在窄屏 ≤1023px 使用浮层触发器 `#book-view` 切换「全部持仓 / 需处理」（两者按断点互斥显示；列排序生效时另有一个 ghost 恢复默认排序按钮） |
| C-50 | 全部宽度下浮层相对触发器底缘的垂直间隙 ∈ [4,12]px（顶栏 8px、Holdings 10px）；窄屏顶栏浮层覆盖 tab 条；CSS 不存在 `calc(100% + 52px)` 与 `calc(100dvh - 102px)`，全站不存在 `.site-menu-scrim` |
| C-51 | 同一视觉单元分隔手段唯一（线 / 底色 / 阴影不叠加，R-31/R-120）；主阅读容器 `.card`/`.section-group`/`.book-group` 及静态子块/统计卡（`.hero-rail summary`/`.hero-rail-cell`/`.hl-chip`/`.market-cell`/`.macro-pill`/`.add-chip`）按 R-24/R-26/R-70 采用透明纸面、无阴影、无外卡框、单条 1px 发丝线，表头不画灰带（粘性用 `--bg`），`--fill-inset-2` 仅限轨道/n/a/sparkline/骨架，同屏实底色块 ≤ 3 处；`.mkt-bar` 无描边；`.add-chip` 不叠状态色条；`.hds-pill` 不叠描边 |
| C-52 | `.site-menu-panel` 只保留一条 `width` 规则（`width: max-content` + `min-width: 140px` + `max-width: min(220px, calc(100dvw - 2 * var(--gutter)))`），其余宽度由 `alignFloat` 兜底 |
| C-53 | 表格表头与数据列按 `.num`/`.txt` 一对一对齐（禁用 `.holdings-table` 的 `:nth-child(2)` 猜测规则，窄屏卡片化同步 `th`）；排序激活态落在内层 `.sort-lbl` 上采用透明底 + `--selected-ink` + 600 + 箭头（废止 `--glass-lens` 块）；同级小标题 `.add-campaign-leg h4`/`.campaign-market h4` 统一为 `--fs-md`/600/1.4；全站 CSS 除大号显示数字（≥21px，倍率 ∈ [1, 1.2]）外，所有 `line-height` 与 `font:` 简写行高只能取 `--lh-tight`(1.3) / `--lh-heading`(1.4) / `--lh-body`(1.5)，禁止 `px` 行高、`var(--btn-h-*)` 行高、`normal` 与离阶倍率 |

---
