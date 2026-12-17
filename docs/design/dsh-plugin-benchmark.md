# 对标 AutoWaterSimu Lite：dsh 插件结构与界面基准

日期：2026-12-17。授权：kcn 要求「先学再做」，只改
`examples/dsh/packages/clawock-dsh` 与其设计文档。

对照物是 `dsh-autowatersimu-lite@0.2.0`（Apache-2.0，作者 endearqb）。
本机 dsh 为 `0.3.0-rc.1`、node 为 `24.22.2`，所以以 v0.2.0 的 API 面为准；
v0.2.1 的 `engines.dsh` 是 `^0.3.0-rc.2`，没有安装、没有运行，只读其源码。
文中的参考插件行号来自 v0.2.0 标签源码树（`client/`、`host/`、`shared/`、
`contracts/`），并已和本地解包 npm 包 `package.json` 核对；外部资料只作参考，
不是本仓的指令。

验证基线：本仓插件源码 `src/` 约 16k 行；本机共有硬门禁见
`examples/dsh/packages/clawock-dsh/README.md:686-691` 与 `.github/workflows/ci.yml:365-407`。
本次执行的门禁与截图方法见 §A2。

## A1 结构对照

| 维度 | 人家怎么做（文件:行） | 我们怎么做（文件:行） | 差距是什么 | 这条差距值不值得抄 |
| --- | --- | --- | --- | --- |
| 目录分层 | 包根按宿主/共享/浏览器/契约/技能/示例分层：`host/`（`host/index.js:16-38`）、`shared/`（`shared/fault.js:1-9`）、`client/` 源码与 `lib/client.js` 产物（`package.json:7-28`）、`contracts/`、`skills/`（7 个技能，各带 `SKILL.md` 与 `assets/`）、`examples/`、`sample.canvas.json` | `src/` 单层平铺（`client.ts` 4404 行、`panel.ts` 2402 行、`styles.module.css` 3352 行），加上 `skills/investment-decision/`（`SKILL.md` + 3 个示例 + 1 份 schema）、`lib/` 生成件；宿主/共享/客户端边界靠文件注释与构建入口区分（`build.mjs:1-23`、`src/index.ts:29-30`、`src/client.ts:4208`） | 物理目录没有表达「宿主 / 共享纯逻辑 / 客户端 / 契约」；`panel.ts` + `copy.ts` 其实已是双端共享层（`src/text.ts:121-125` 与 `src/client.ts` 同读），但「host / shared」只能靠读文件知道 | **不急着抄目录搬家。** 物理搬家会改 typert 生成器的输入路径（`build.mjs:12-18`）、所有测试的 `PLUGIN` 路径，收益主要是可读性；现在更值得在 README/设计文档里画一张归属图，而不是为了形似重排 16k 行。 |
| 客户端注入面 | `package.json:40-51` 显式声明 10 个宿主 UI/API 包（layout/sidebar/sidebar-right/session/commands/input-trigger/chat/tool/workspace/remotes）；`client/index.tsx:479-488` 注入 8 个服务；`client/index.tsx:523-591` 注册 `main`、`sidebar.panellist`、`tool.call.toolview`、`sidebar.right.pane.tab`、会话命令回执与斜杠命令 | `package.json:120-127` 只有 `dsh.client.platform = "web"`，没有 `inject` 列表；`src/client.ts:4208` 只注入 `['slots','remote','layout','locale']`；`src/client.ts:4317-4393` 注册 `conversation.view`、`main`、`sidebar.panellist`，旧宿主回退 `conversation.session.header.utilities`；右侧栏只在点击文件时 `ctx.get('sidebarRight')` 取用（`src/client.ts:4346-4359`） | 我们只挂了会话 tab、左侧栏入口和主页面，没有聊天命令回执、工具卡片、右侧栏常驻 tab；也没有声明宿主 UI 包依赖，因此没有直接用官方 `Button/Menu/StateDot` 等原语（参考 `client/Workbench.tsx:16`、`client/WorkspaceNav.tsx:5`、`client/RunPanel.tsx:946`） | **需要设计判断，不直接抄。** 多注册右侧栏/聊天命令/工具卡会改变信息架构与宿主依赖，且 v0.2.1 已要求新的 dsh rc；kcn 的使用面是手机侧栏 rail，先把现有入口做清楚比多开入口更重要。官方原语替换是后续单列评估项。 |
| 契约 | JSON Schema 9 份（`contracts/compute_job.v1.json:1-58`、`contracts/compute_result.v1.json:1-70` 等），`compile-contracts.mjs:14-47` 用 Ajv 编译成 `lib/contracts.cjs`，宿主在运行时真的调用 `validateContract`（`host/compile-job.js:20-21,414-415`、`host/run-files.js:6-7,60,110,121`） | 没有 Remote 线的 JSON Schema；类型集中在 `src/types.ts:285-588`，由 typert 生成反射/编解码（`src/typert.*`、`build.mjs:3-10`）；技能侧另有一份决策 schema（`skills/investment-decision/references/decision.schema.json:1-50`）；spec 钉住线字段和 codec 契约（`tests/decision_studio_plugin.spec.js:2573-2610`） | 宿主与客户端的队列/额度 wire 形状靠生成代码和测试保证，没有独立 schema 文件与运行时二次校验；跨版本升级时错误表现是解析失败而不是带码故障 | **需要设计判断。** 参考的 schema 同时服务 Python worker/任务文件，是计算包边界；我们的 Remote 已经由 typert 生成并双向校验，再叠一层 Ajv 是重复，除非要对外发布 wire 契约。先保留现状。 |
| 故障码 + 中文处置建议 | `shared/fault.js:1-9` 定义 `Fault(code, status, detail, context)`；`host/setup.js:22-42` 每个 code 一句中文 `advice`（如 `PACKAGE_MISSING: "请选择此版本的 Lite 计算包，或联网后重试。"`）；`host/routes.js:317-323` 把 code/detail/context 原样回给客户端；`client/RunPanel.tsx:476-535` 把错误折成 `{title,state,tone,why,code,facts,actions}`，`client/RunPanel.tsx:884-918` 统一渲染成带按钮的 notice；`client/StartCard.tsx:164-179` 错误带下一步动作按钮，`client/BoundSessions.tsx:64-68` 读取失败带「重试」 | 多数错误只有事实句：`src/copy.ts:104` `queue.readFailed`、`src/copy.ts:88` `balance.readFailed`、`src/copy.ts:178` `workbench.provider.readFailed`、`src/copy.ts:367` `stats.unavailable`；`src/panel.ts:2090-2108` 的 notices 是「一条事实」；UI 在 `src/client.ts` 各渲染点把事实直接画出。只有 `queue.ops.skew`、`queue.brief.noDir`、`queue.a.logNoDir` 等少数句子自带下一步 | 缺少「code → 一句建议」的统一表；错误和下一步没有成对出现，尤其冷读失败（额度/队列/统计）没有重试动作，也没有说明该看哪里；本 PR 先在 Workbench 的读失败面补上建议+重试，action toast 等仍未补 | **值得抄，且本 PR 已直接抄了呈现部分**：`src/copy.ts:179` 新增 `workbench.retryAdvice`，`src/client.ts:3455-3506,3673-3682,3716-3739` 在空/错/读失败状态配对事实与下一步，并给可点的「重试」。完整的 code→建议表留作 A4 第二类。 |
| 技能包 | 7 个技能目录，各自 `SKILL.md` + `assets/`（`skills/aw-bsm1-benchmark/SKILL.md:1-34`、`skills/aw-clarifier-setup/` 等），宿主用 `dsh-skill-filesystem` 直接挂 `bundledSkillDir`（`host/index.js:27-32`） | 1 个技能 `skills/investment-decision/`（`SKILL.md`、3 个示例 JSON、`references/decision-contract.md` 与 schema） | 技能数量少，覆盖面只围绕投资决策工作流；不是界面问题 | **不抄（内容/产品范围）。** 参考插件 7 个技能对应水处理建模的不同操作路径；我们的技能边界是 clawock 的四步决策，扩技能要 kcn 定产品内容。 |
| 界面组织 | 左侧工作区树 + 画布式节点图（节点带容量/读数/方向箭头/状态徽标，`client/ProcessNode.tsx:151-181`）；顶部 `模型 / 结果` 胶囊 tab（`client/WorkspaceNav.tsx:49-78`）；模型画布上方项目栏、下方浮动 `RunPanel`（`client/Workbench.tsx:620-654,994-1033`）；底部状态条（计算环境灯/标签、运行设置、预检按钮、运行记录，`client/RunPanel.tsx:933-1068`）；`计算环境` 抽屉（平台/组件/工作区/安装位置/进度/自检/导出脱敏诊断，`client/SetupPanel.tsx:172-267`）；结果页独立时间条与空态行动（`client/ResultView.tsx:565-593,637-674`） | Workbench 是宿主原生页面语法：标题+刷新、分段 tab `任务/提供方/概况`、任务列表/详情双栏（≥1200px）、详情层（巡检/统计/历史，返回条+焦点归还）、sheet 浮层；侧栏入口是 `sidebar.panellist` 的工作台图标，会话内另有 Decision Mind tab（`src/client.ts:3875-3958`、`docs/design/workbench-conformance.md:1-120`、`docs/design/workbench-geometry.md:1-75`） | 参考是「画布工作台 + 浮动胶囊工具条」，我们是「宿主页面 + 列表/详情 + 折叠分段」；参考有常驻底部状态条和独立结果空态动作，我们的空/错/加载态此前混在一起（见 A2/A3） | **信息架构不抄。** 画布节点图、结果时间条是水处理领域形态；我们的队列/额度更适合列表与事实行。**只抄状态/错误/空态的处理方式**，已在 B 阶段做掉。 |
| 状态/空态/错误模式 | `SetupPanel.tsx:117-149` 用「phase → 短标签 + 圆点」统一，`SetupPanel.tsx:178-212` 给出原因/说明；`ResultView.tsx:650-668` 明确区分 foreign/error/loading/empty，空态带一个主行动按钮；`StartCard.tsx:164-179` 错误卡片带动作，`BoundSessions.tsx:64-70` 错误带重试、加载写「正在读取…」 | 改前：`src/client.ts` 的 `renderQueue` 在空列表分支先返回空态（base line 3449-3463），`useTaskQueue` 初始 `loading:false`（base line 1034-1035），于是任务队列读取中/读取失败/宿主无派发器都会显示「暂无待办 / 上次巡检 — · 无未决」；Providers 冷读失败只有标题+图标（base line 3669-3681）。改后：加载/错误/无派发器/真空四态分开（`src/client.ts:3464-3506`），错误带建议+重试（`src/client.ts:3484-3490,3715-3739`），提供方异常原因进正文（`src/client.ts:2779-2781`、`src/panel.ts:1103-1104,1261`） | 改前是 A3 里最严重的：**错误被当成空态，空态又断言了未知的巡检结论**；读失败无下一步 | **值得抄，本 PR 已直接抄**，且不改信息架构/聊天口径。 |
| 构建与生成件纪律 | `package.json:54-63` 有 `lint/typecheck/build/test`；`lib/contracts.cjs` 由 schema 编译生成；`lib/client.js` 是单文件 bundle | `build.mjs:1-23` 三遍构建（host + typert 生成、client CSS Modules 内联、声明），`lib/` 提交入库，CI 重建并 `git diff --exit-code`（`.github/workflows/ci.yml:365-386`）；另有独立 tarball 安装契约测试（`tests/dsh_plugin_package_contract.mjs:1-140`） | 我们已有更严格的包契约与零漂移闸；没有缺失要补 | **不需要抄。** 参考的约定我们已具备；不需要为了相似再加一套。 |
| 验证面 | 参考带 `tests/*.test.mjs`、`verify-ui.mjs`、`typecheck-baseline.json`；UI 验证用独立宿主 | 我们：`tests/decision_studio_plugin.spec.js`（95 项，含渲染与双语文案）、`tests/workbench_fsm.spec.js`、`tests/workbench_typography.spec.js`、`tests/workbench_tokens.spec.js`、`tests/workbench_overlap.spec.js`（真实 bundle 的 WebKit/Chromium 几何矩阵）、`tests/dsh_plugin_package_contract.mjs`、`tests/test_dsh_client_bundle.py` | 没有明显缺口；参考的 UI 视觉验证更依赖自带宿主，我们更多是真实 bundle + 矩阵 | **不抄。** 保留我们已有门禁，不另造测试体系。 |

## A2 界面差距（任务筹码 / Workbench）

### 对照维度

| 维度 | 人家的做法（文件:行） | 我们改前（base `b2221c056`） | 改后（本 PR） | 差距判断 |
| --- | --- | --- | --- | --- |
| 信息层级 | 顶部标题/操作、浮层 tab、画布、底部状态条；`SetupPanel.tsx:172-267` 把平台/组件/工作区/安装位置/进度/动作收在一张卡；结果与模型分页（`WorkspaceNav.tsx:49-78`） | 标题+刷新→分段 tab→队列/详情，层级本身清楚；但任务空列表、加载、读失败共享同一块空白（base `client.ts:3449-3463`） | 标题/刷新/tab 不变；空列表区按状态切换 `loading/error/unavailable/empty`，错误区多一行建议和一个主按钮（`client.ts:3464-3506`） | 不需要照搬画布式层级；需要把「状态层级」补在空列表区，已补 |
| 状态表达 | 每个阶段都有短标签+圆点+原因（`SetupPanel.tsx:117-149`）；运行条同时显示状态/用时/进度（`RunPanel.tsx:1033-1064`） | 状态芯片/角色齐全（`src/panel.ts:513-570`），但提供方 `stale/unknown/failed` 的原因只在 `title`/`aria-label`（`panel.ts:1078-1101`、base `panel.ts:1248-1261` 没有 `note`），手机上无 hover 看不到 | `ProviderRowView.note` 取 `BalanceRow.note`（`panel.ts:1103-1104,1261`），`WorkbenchProviderRow` 在行内显示原因行（`client.ts:2779-2781`、`styles.module.css:2787`），健康行不增加高度 | 值得抄：状态不能只靠颜色/徽标/悬停；原因要成为可见文字（已做） |
| 错误表达 | `Fault` code + `advice` 中文建议（`host/setup.js:22-42`），UI notice 有标题/状态/原因/code/facts/动作按钮（`RunPanel.tsx:476-535,884-918`）；读取失败带重试（`BoundSessions.tsx:64-68`） | 读失败只有「事实句」：`queue.readFailed`、`workbench.provider.readFailed`、`stats.unavailable`；Providers 冷读失败连重试按钮都没有（base `client.ts:3670-3681`） | 错误事实句保留原 key；另起 `workbench.retryAdvice`（`copy.ts:179`）配对一行「点『重试』或右上角刷新…查看 dsh 日志」，并给 `重试` 按钮（`client.ts:3455-3462,3484-3490,3722-3738`）；stats 错误已有重试，补同一行建议（`client.ts:3673-3682`）；有行时的队列/额度错误也用 `role=alert` + 建议（`client.ts:3593-3595,3734-3739`） | 值得抄，已做；但「action toast」仍是只有事实，见 A3 剩余项 |
| 空态 | 结果空态一句话说清原因+下一步，并给主行动按钮（`ResultView.tsx:661-668`）；读取中用 `role=status`（`ResultView.tsx:656-657`） | 任务空态有「提供方 ›」出口，但空态 meta 固定写「上次巡检 {time} · 无未决」，没有巡检记录时渲染成「上次巡检 — · 无未决」（base `copy.ts:186`） | 空态保留「暂无待办 / 需要处理的任务会出现在这里 / 提供方 ›」；巡检时间未知时改说「还没有巡检记录」（`copy.ts:187`、`client.ts:3503`）；宿主无派发器时用「此主机没有派发队列；额度仍可查看」+提供方出口（`client.ts:3492-3497`） | 值得抄：空态必须是真判断，不能拿未知当无未决；已做 |
| 密度 | 参考浮层/胶囊较多，信息靠画布和弹窗分层；列表/事实卡用行分隔 | 我们保持 62px 行、44px 组头、390px 手机单列，不改健康态密度；改动只在错误/异常行追加建议或原因行 | 健康行未加装饰；`wb-prov-note` 只在该 provider 有 note 时出现；`wb-advice` 只在错误/警示出现；空态按钮高按宿主 EmptyState 契约 44px（`workbench-conformance.md` 表格） | 保持；不为看起来更满加装饰 |
| 窄屏（390px） | 参考 `@container` 多处收缩（`Workbench.module.css:19-35`、`RunPanel.module.css:23-42`、`StartCard.module.css:19-58`），但整体仍是桌面画布工作台 | Workbench 手机单列、20px 页边、44px tab/返回/折叠/行，底部留 72px 安全区（`styles.module.css:3339-3345`） | 新错误态在 390px 下标题/建议完整换行，不截断；重试按钮 44px 高；390 与 1440 截图见下 | 已成立；未把桌面画布/状态条塞进窄屏 |
| 手机 | 参考用宿主 `Button` 等原语保证基本触控 | kcn 只用手机：改前任务读取失败显示成「暂无待办」，手机上尤其误判为“真没任务”；提供方 stale 原因看不到 | 见 A2 截图：手机端 390×844 下错误事实+建议+重试三层齐全；`stale` 行直接显示「刷新失败,显示 今天 HH:MM 的读数」 | 值得抄的核心是「手机上不依赖 hover 也能看到原因和下一步」，已做 |

### 改前 / 改后截图

方法：用本仓 `tests/workbench_overlap.spec.js` 的同一套 React 18 + 真实
`lib/client.js` 渲染夹具，在 `/root/scratch/dsh-plugin-benchmark/` 的临时副本上
只增加了任务读取失败/加载/空态几个 state（不提交测试改动）。浏览器为
Playwright WebKit `2311`（与本机 `~/.cache/ms-playwright/webkit-2311`、
`playwright-core 1.61.1` 修订号匹配），窄屏 390×844、宽屏 1440×900；
改前 bundle 来自 `git show b2221c056:examples/dsh/packages/clawock-dsh/lib/client.js`，
改后来自 worktree `npm run build`。截图用夹具而非 live 主机数据，避免把真实
任务名/路径带进公开仓库；夹具状态与 `workbench_overlap.spec.js` 相同。

**任务读取失败（手机 390×844）**：改前把读失败当成空态，还断言「无未决」；
改后是失败事实 +「点『重试』或右上角刷新再试一次；仍失败请查看 dsh 日志。」+ 44px 重试按钮。

![任务读取失败改前 390](workbench-error-tasks-before-390.png)
![任务读取失败改后 390](workbench-error-tasks-after-390.png)

**任务读取失败（宽屏 1440×900）**：同一状态在桌面左列也走同一套错误态，
右列保持「选择一件任务」，不再把错误藏在左列空白里。

![任务读取失败改前 1440](workbench-error-tasks-before-1440.png)
![任务读取失败改后 1440](workbench-error-tasks-after-1440.png)

**提供方额度读取失败（390 / 1440）**：改前只有图标和事实句，无下一步；
改后保留事实句（`workbench_overlap.spec.js` 的 `error-prose` 仍断言标题文本），
下面多建议行与重试按钮。

![额度读取失败改前 390](workbench-error-providers-before-390.png)
![额度读取失败改后 390](workbench-error-providers-after-390.png)
![额度读取失败改前 1440](workbench-error-providers-before-1440.png)
![额度读取失败改后 1440](workbench-error-providers-after-1440.png)

**提供方旧读数（390）**：改前 `MiniMax` 行只有「旧读数」徽标和重置时刻，
失败原因只在 hover 的 `title`；改后在行内常显原因文字，行高只在异常行增加。

![提供方旧读数改前 390](workbench-providers-stale-before-390.png)
![提供方旧读数改后 390](workbench-providers-stale-after-390.png)

**任务加载中（390）**：改前加载中显示「暂无待办 / 无未决」；改后只显示
`正在读取派发队列…`，带 `role=status`，不冒充空态。

![任务加载中改前 390](workbench-loading-before-390.png)
![任务加载中改后 390](workbench-loading-after-390.png)

### 本机验证记录（本次执行）

- `npm ci --include=dev --no-audit --no-fund` → `npm run build`：通过（worktree
  `/root/worktrees/dsh-plugin-benchmark`，node 24.22.2）。
- `node tests/decision_studio_plugin.spec.js`：95/95 通过。
- `node tests/workbench_fsm.spec.js`：6/6 通过。
- `node tests/workbench_typography.spec.js`：5/5 通过。
- `node tests/workbench_tokens.spec.js`：11/11 通过。
- `NODE_PATH=/root/node_modules node tests/workbench_overlap.spec.js`：
  `tasks,providers,overview,stats,empty,read-failed,loading,desktop-*` 11 个状态
  全部 `overlaps=0 gaugeFailures=0 typographyFailures=0 pageErrors=0`；
  `HOSTDIFF` 仍在允许误差内（390px 0.31%，1280px 0.41%）。
- 截图：WebKit 2311，390×844 与 1440×900，改前/改后各 10 个状态，无 pageerror，
  截图目录 `/root/scratch/dsh-plugin-benchmark/webkit-{before,after}/`。
- 未做的验证：未跑整套 CI（按任务约定交 CI）；未把本分支装进本机 profile
  （dsh 0.3.0-rc.1 / node 24.22.2 约束）；未改真机 Safari 安全区（属于设备复核）。

## A3 契约与错误

### 人家怎么配对错误与建议

- `shared/fault.js:1-9`：`Fault` 带 `code`、`status`、`detail`、`context`；
- `host/setup.js:22-42`：`advice` 表把每个 code 映射成一句中文处置建议，
  例如 `NOT_ENOUGH_SPACE` →「空间不足，释放空间后重试。」、`SETUP_FAILED` →
  「准备中断；可以重试，项目数据已保留。」；`checkExplanation` 把自检原因也接到
  「请点击『重试准备』，若再次失败，请导出脱敏诊断。」；
- `host/routes.js:317-323`：HTTP 错误统一返回 `{error: code, detail, context}`；
- 客户端 `RunPanel.tsx:476-535` 按 `code` 构造 notice（标题、状态词、原因、
  code、facts、actions），`RunPanel.tsx:884-918` 用按钮把建议变成可执行动作；
  读取类失败在 `BoundSessions.tsx:64-68` 直接给「重试」。

### 我们现在的错误呈现

改前（base `b2221c056`）的几类错误：

| 错误面 | 现在的写法（改前） | 只有事实/有没有下一步 | 改后 |
| --- | --- | --- | --- |
| Workbench 任务队列读取失败 | `src/client.ts` base 3449-3463 空列表分支先返回空态；`copy.ts` base 104 `queue.readFailed` 只有事实句；`useTaskQueue` base 1034-1035 初始 `loading:false` | **最严重：连事实都没显示**，显示「暂无待办 / 上次巡检 — · 无未决」，没有下一步 | 错误态：`client.ts:3464-3506`；事实 `queue.readFailed` + 建议 `workbench.retryAdvice` + `重试`（`queue.refresh()`） |
| Workbench 任务加载中 | 同上，空列表分支 | 无（冒充空态） | `client.ts:3478-3483` 只显示 `panel.queueLoading`，`role=status` |
| Workbench 任务宿主无派发队列 | 同上，空列表分支 | 无（冒充空态且写「无未决」） | `client.ts:3492-3497` 显示 `panel.queueUnavailable` + 提供方入口 |
| Workbench 任务真空 | 空态 meta 固定「上次巡检 {time} · 无未决」，时间未知渲染成 `—` | 有提供方出口，但未巡检也断言「无未决」 | `client.ts:3499-3505` 巡检未知改「还没有巡检记录」；提供方出口保留 |
| Workbench 提供方额度读取失败（无行） | base `client.ts` 3669-3681：标题 = `workbench.provider.readFailed`，无 body/action | **只有事实，无下一步** | `client.ts:3715-3731`：标题事实保留 + `workbench.retryAdvice` + `重试`（`balances.refresh()`），`role=alert` |
| Workbench 提供方额度读取失败（有行） | base `client.ts` 3683-3686：`<div role=status>` 只有事实句 | 只有事实，无下一步 | `client.ts:3733-3739`：`role=alert` + 建议 + 重试 |
| Workbench 统计读取失败 | base `client.ts` 约 3630-3636：`tq-stats-error` 有事实句和已有 `重试`（`data-tq-stats-retry`） | 有事实+按钮，但无「仍失败看哪里」建议 | `client.ts:3673-3682`：保留已有重试按钮（测试仍找 `data-tq-stats-retry`），补 `wb-advice` 建议 |
| Workbench 队列 stale/失败但有旧行 | `panelNotices` 产出事实 notice（`panel.ts:2090-2108`），没有下一步 | 只有事实 | `client.ts:3589-3595` 在 notices 下补 `wb-advice`；**不改 `panelNotices` 文本以保持 `/dispatch-list` 聊天镜像口径** |
| 提供方 stale/unknown/failed 行 | `panel.ts:1078-1101` 无 `note` 字段；base `panel.ts:1248-1261` 不返回 note；`client.ts:2720-2782` 只有 chip/读数，原因只在 `title`/`aria-label` | 手机无 hover：只有「旧读数/数据不可用」，无原因/下一步 | `panel.ts:1103-1104,1261` 透传 `BalanceRow.note`；`client.ts:2779-2781` 行内渲染 `wb-prov-note`（原因），健康行不变 |
| 详情操作失败 toast | `copy.ts:251` `queue.r.failed` =「没成功：{message}」；`client.ts:3242` 等 | **仍只有事实**（动作可再点一次，但没有写下一步） | 未改（保持 toast 短；A4 第二类/剩余清单） |
| 详情按需读取失败 toast（brief/log/timeline/picker） | `copy.ts:250` `queue.a.readFailed` =「读取失败：{message}」；`client.ts:3287,3300,3343,3366,3384` | **仍只有事实**；部分场景有 inline 说明（见下） | 未改（同上） |
| 任务书/日志预览失败 | `queue.brief.noDir`（`copy.ts:325`）说「重启 dsh 后才能打开」有下一步；`queue.brief.noSession/noService` 说已内联显示；`queue.brief.failed`（`copy.ts:326`）给文件路径但无下一步；`queue.a.logNoDir` 说更新插件重启；log 预览失败说已显示最近 80 行 | 多数有下一步或 fallback；`queue.brief.failed` 仍只有事实+路径 | 保留；未在本 PR 改动作 toast/预览失败文案 |
| 旧宿主余额弹层 / 页头芯片 | `copy.ts:88` `balance.readFailed`；`client.ts:767-790,867-919`（base） | 弹层顶部有刷新按钮，但失败文案本身只有事实；只用于没有 keyed main panel 的旧宿主 | 未改（当前宿主走 Workbench；旧宿主不是主面） |
| Decision Mind 账本读不到 | `copy.ts:54` `trace.unreadable` 解释原因「不是没有成交」；`client.ts:4010-4013` 只渲染 `'Decision Mind: ' + data.error` | 只有原因，没有重试/下一步 | 未改（需要先决定是否给 Decision Mind 加显式重试；属另一个 tab 的交互改动） |
| ops 入口缺失/不一致 | `copy.ts:235` `queue.ops.missing` 只有「操作已停用：{error}」；`queue.ops.skew` 给出 `ops/host/install_task_queue_ops.sh` | skew 有下一步；missing 未说安装哪个脚本 | 未改（ops 缺失时脚本也可能不在，留给 A4 第二类统一错误表） |

## A4 可借鉴清单

### 1) 可直接抄（本 PR 已做，纯呈现层）

1. **读失败/错误成对给「事实 + 中文建议 + 重试动作」**：抄参考
   `host/setup.js:22-42` 的 advice 思路与 `BoundSessions.tsx:64-68` /
   `StartCard.tsx:164-179` 的「错误旁边给动作」。落地：`workbench.retry`/
   `workbench.retryAdvice`（`copy.ts:179`），`client.ts:3455-3506,3673-3682,3716-3739`。
2. **加载 / 空 / 错误 / 无能力四态分离**：抄参考 `ResultView.tsx:650-668`
   对 loading/empty/error 的明确分支。落地：`client.ts:3464-3506`；修掉
   「读失败/加载中显示暂无待办」「未巡检显示无未决」两个误导。
3. **异常状态行内常显原因**：抄参考状态卡「状态 + 原因」并列
   （`SetupPanel.tsx:178-212`、`RunPanel.tsx:885-897`）。落地：
   `panel.ts:1103-1104,1261` + `client.ts:2779-2781` + `styles.module.css:2787`；
   手机无 hover 也能读 `stale` 原因。
4. **无障碍语义**：错误 `role=alert`、加载 `role=status`（参考
   `ResultView.tsx:656-657`、`StartCard.tsx:165`）；空态动作 44px 高按
   `docs/design/workbench-conformance.md` 的 EmptyState 契约对齐。

以上不改变信息架构、不改 `/dispatch-list` / `/dispatch-stats` 输出（没有动
`panelNotices` 的文本或 `text.ts`、`chat.ts` 口径），每项可单独 revert。

### 2) 需要设计判断（先列方案，等 kcn 点头；本 PR 不做）

1. **把「故障码 → 建议」做成契约表**：参考 `host/setup.js:22-42`；
   我们目前 Remote/`queueAction` 失败是字符串（`src/index.ts:182-185`，
   `queueAction` 返回 `{ok:false, code, message}`），ops 退出码在 host
   `task_queue_ops.py` 侧是 2/3/4/5/6 等。方案：在 host 映射稳定 code +
   共享 advice，客户端统一 notice 卡（带动作）。代价：动 host/remote 契约与
   所有 toast/notice 测试；风险：改到聊天镜像时须同步 kcn。
2. **采用宿主 UI 原语与 `dsh.client.inject`**：参考 `package.json:40-51`、
   `client/Workbench.tsx:16` 等。方案：加 `@deepseek-ai/dsh-client-ui-primitives`
   依赖，替换自绘 Button/Chip/Sheet。代价：依赖与构建变重、rc.1 版本锁；
   风险：CSS Modules 与类型/测试大改；需要先决定是否要扩展到右侧栏 tab/工具卡。
3. **常驻底部状态条 / 结果一句话**：参考 `RunPanel.tsx:933-1068`；
   可在 Workbench 顶部或底部加当前巡检/队列/额度的一句话状态与主操作。
   代价：占手机高度、与 tabs/详情层抢焦点；风险：违背「每屏一个主任务」；
   需要交互稿与 390px 截图验收。
4. **JSON Schema + 运行时校验 Remote 契约**：参考 `contracts/*.json` +
   `compile-contracts.mjs:14-47`。方案：为 `TaskQueueResult`/`BalancesResult` 等
   补 schema 并在 host `@Remote` 返回前校验。代价：新增构建步骤与生成件；
   风险：与 typert 生成 codecs 重复，且可能让旧 host/新 client 的兼容策略更硬。
5. **目录拆成 `host/ shared/ lib/`**：参考 `package.json:15-28`；收益是可读性，
   代价是改 `build.mjs` 输入、typert 路径和全部测试路径；本 PR 不做。
6. **扩展技能数量**：参考 7 个技能带 assets；我们只有 `investment-decision`；
   增加技能是产品内容决定，不是视觉优化。

### 3) 不适合我们（不抄，写明原因）

- **画布节点图 / 反应模型 / 水处理求解器 / 离线计算包 / `contracts/` 的计算
  契约**：参考 `client/Workbench.tsx:620-654`、`client/ProcessNode.tsx:151-181`、
  `host/setup.js:44-84` 等服务于水处理建模与本地 Python 计算；我们是投资决策/
  只读派发控制面插件（README 的「它不做什么」），加这些既无场景又增依赖。
- **桌面工作区树 + 右侧栏编辑 + 浮动画布胶囊**：参考 `client/ModelHome.tsx:36-56`、
  `client/WorkspaceNav.tsx:49-78`、`client/index.tsx:537-590`；kcn 只用手机，
  侧栏常驻 56px rail，宿主布局也不提供这种画布区；照搬会破坏窄屏优先级。
- **导出脱敏诊断 / 写文件 / 项目文件夹选择 / ZIP 导入**：参考
  `SetupPanel.tsx:97-115,189-267`；我们没有本地计算环境，插件当前只读
  （除已有 ops 写入口 `src/index.ts:182-185`），新增下载/写文件是能力扩张与
  隐私面，需单独授权。
- **多技能的完整水处理工作流**：见上，不是视觉差距，也没有对应数据/工具。

## 剩余清单与需要 kcn 点头的动作

**本 PR 没做的改进及原因**

- 失败 toast 的「下一步」：`queue.r.failed`、`queue.a.readFailed` 仍只有事实；
  它们是一次性提示，改成整段建议+按钮会挤占详情底部状态条，适合并入
  A4 第二类的统一故障码/建议表一起做。
- 旧宿主余额弹层与 Decision Mind 的读失败文案：不在当前 Workbench 主路径，
  改动需要先定旧宿主兼容与 Decision Mind 重试交互。
- 28px 图标按钮（刷新、置顶星标等）的 44px 触摸热区：已有布局契约和
  shadow 测试钉住当前几何；本次只把空态动作对齐 44px，未动既有工具条。
- 「故障码 + 建议」完整表、宿主原语、底部状态条、JSON Schema 校验、
  host/shared 目录拆分、技能扩展：均属 A4 第二类，等 kcn 决策。

**需要 kcn 点头的具体动作**

1. 是否把 `task_queue_ops.py` 的退出码与网关 Remote 失败统一成稳定
   fault code + 中文 advice 表，并让详情底部 toast 也带「下一步」？
2. 是否允许加 `@deepseek-ai/dsh-client-ui-primitives` 依赖并采用
   `dsh.client.inject` 的官方原语/右侧栏 tab（会改构建依赖与信息架构）。
3. 是否要在 Workbench 加常驻底部状态条/结果一句话（需先在 390px 上确认
   不与详情层和底部安全区冲突）。
4. 是否要为 Remote/队列契约增加 JSON Schema 运行时校验或把 `src/` 拆成
   `host/shared/lib`（属于工程层，不影响当前用户界面）。

## 一句话结论

**我们这个插件最该先抄人家的三样**：① 每个失败都成对给出「事实 + 中文处置建议
+ 可点下一步（重试/刷新）」；② 加载 / 空 / 错误 / 无能力四态明确分开，空态给
出口、加载不冒充空；③ 异常状态行把原因写在行内（不靠 hover、颜色或徽标），
让手机和窄屏也能读懂。
