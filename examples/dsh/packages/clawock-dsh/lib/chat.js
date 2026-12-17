import { homedir } from "node:os";
import { join } from "node:path";
import { n as taskQueueConfig, t as createBalanceReader } from "./desk.js";
import { _usedLevel, balanceAmount } from "./levels.js";
import { createTaskQueueService } from "./taskqueue.js";
// src/copy.ts
/**
* This plugin's copy, in the locales the browser client ships (`zh`, `en` —
* `dsh-client-locale`'s LOCALE_IDS). Keys are grouped by surface; the two
* dictionaries must carry the same key set, which `tests/decision_studio_plugin.spec.js`
* enforces so a missing translation cannot ship.
*/
const dictionaries = {
	zh: {
		"action.buy": "买入",
		"action.add": "加仓",
		"action.trim": "减仓",
		"action.sell": "卖出",
		"action.cut": "割肉",
		"action.hold": "持有",
		"action.trim_on_rebound": "反弹减仓",
		"action.t_only": "仅T+0",
		"action.add_only_on_trigger": "触发加仓",
		"action.reject": "不加",
		"action.watch": "观望",
		"action.abstain": "弃权",
		"driver.technical": "技术面",
		"driver.fundamental": "基本面",
		"driver.sentiment": "情绪面",
		"driver.mixed": "混合",
		"driver.risk_rule": "风控规则",
		"driver.catalyst": "催化",
		"driver.influencer": "影响力",
		"driver.macro": "宏观",
		"driver.peer": "同行",
		"exe.followed": "遵守了计划",
		"exe.not_followed": "没按计划",
		"exe.unknown": "未标注",
		"align.same": "与计划同向",
		"align.opposite": "与计划反向",
		"align.other": "计划未指向买卖",
		"emo.fomo": "追高冲动",
		"emo.revenge": "报复性",
		"emo.averaging_down": "摊薄冲动",
		"emo.fear": "恐慌",
		"emo.euphoria": "亢奋",
		"emo.calm": "平静",
		"emo.mixed": "混合",
		"filter.all": "全部",
		"filter.miss": "无当日计划",
		"filter.unverified": "计划未核验",
		"filter.sold": "卖出复盘",
		"filter.dec": "有当日计划",
		"t1.up": "涨",
		"t1.down": "跌",
		"t1.soldEarly": "卖飞",
		"t1.soldRight": "卖对",
		"t1.flat": "持平",
		"time.today": "今天",
		"time.yesterday": "昨天",
		"time.daysAgo": "{days}天前",
		"time.date": "{month}月{day}日",
		"time.weekday.0": "周日",
		"time.weekday.1": "周一",
		"time.weekday.2": "周二",
		"time.weekday.3": "周三",
		"time.weekday.4": "周四",
		"time.weekday.5": "周五",
		"time.weekday.6": "周六",
		"trace.title": "决策轨迹",
		"trace.subtitle": "一笔真实成交 + 当时写下的计划 + 官方收盘给的结果",
		"trace.staleSuffix": " · 更新失败,显示此前快照",
		"trace.unreadable": "读不到工作区的 portfolio.json(CLAWOCK_WORKSPACE 未指向 clawock 工作区,或账本无法解析),不是没有成交",
		"trace.titleWithPlan": "决策轨迹 · {date}",
		"trace.titleNoPlan": "决策轨迹 · 无当日计划",
		"trace.titleLedgerUnavailable": "决策轨迹 · 计划未核验",
		"trace.ledgerUnavailable": "决策账本无法读取或解析",
		"trace.planThen": "当时的计划",
		"trace.noPlanRecord": "这一天没有该标的的计划记录",
		"trace.realFill": "真实成交",
		"trace.t1Close": "T+1 收盘",
		"trace.t1Pending": "T+1 未判",
		"trace.reconstructedFill": "建仓占位(账本之前已持有,无成交)",
		"trace.t1Reconstructed": "建仓占位 · 不判 T+1",
		"trace.unpaired": "这笔成交在决策账本里找不到前后 3 天的同标的计划:成交是真的,当时的判断没有留下记录。",
		"trace.sharesAt": " 股 @ ",
		"trace.shares": " 股",
		"trace.confidence": " · 信心 ",
		"trace.trigger": "触发条件: ",
		"trace.selfGrade": "账本自评: ",
		"trace.realized": "本笔已实现",
		"trace.pnl": "本笔盈亏",
		"trace.openPosition": "持仓中 · 盈亏未知",
		"trace.closedPosition": "该持仓已清",
		"trace.floating": "该持仓当前浮动 ({ticker} 全仓,非本笔)",
		"trace.why": "为什么 ",
		"trace.emotion": "情绪 ",
		"trace.note": "备注 ",
		"trace.holding": "持仓",
		"trace.opposite": "反向",
		"trace.market.hk": "港",
		"trace.market.us": "美",
		"trace.partial": "部分合计",
		"trace.omittedTrades": "{count} 条成交记录无法读取",
		"trace.realizedUsd": "已实现 (USD 等值)",
		"trace.realizedUsdNoRate": "已实现 (USD 等值 · HKD 未折算)",
		"trace.t1Tally": "T+1 卖飞/卖对/持平 · 判出 {rated}/{sells} 笔卖出",
		"trace.t1Sideless": " · {sideless} 笔无侧向",
		"trace.matched": "有当日计划",
		"trace.reversed": " · 反向 {reversed}",
		"trace.more": "显示更早的 {fills} 笔成交",
		"trace.less": "收起,只显示最近 {groups} 组",
		"trace.empty": "没有符合条件的成交",
		"trace.fillCount": "{count} 笔成交",
		"trace.placeholderCount": "{count} 笔建仓占位（无成交）",
		"trace.dateUnknown": "日期未知",
		"balance.loading": "余额加载中",
		"balance.unconfigured": "未配置",
		"balance.unconfiguredKey": "未配置 API Key",
		"balance.fetchFailed": "余额获取失败",
		"balance.windowsUsed": "配额窗口已使用",
		"balance.used": "已用",
		"balance.usedValue": "已用 {percent}",
		"balance.apiBalance": "API 余额",
		"balance.balanceShort": "余额",
		"balance.staleShort": "旧读数",
		"balance.granted": "赠金 ",
		"balance.toppedUp": "充值 ",
		"balance.insufficient": "官方接口判定余额不足",
		"balance.staleWith": "刷新失败,显示最近一次: {message}",
		"balance.stale": "刷新失败,显示最近一次",
		"balance.staleAt": "刷新失败,显示 {time} 的读数",
		"balance.windowAt": "窗口已使用达 {percent}%",
		"balance.lowMoney": "余额偏低,低于阈值 {amount}",
		"balance.panelTitle": "各模型服务余额",
		"balance.panelHeading": "API 余额",
		"balance.refreshAll": "刷新全部余额",
		"balance.refreshNow": "立即刷新",
		"balance.readFailed": "余额读取失败:{message}",
		"balance.reading": "正在读取各服务余额…",
		"balance.noProviders": "没有可用的余额来源",
		"balance.otherProviders": "(点击查看其他服务)",
		"balance.unknownError": "未知错误",
		"balance.windowNote": "{label} 已用 {percent}%",
		"balance.windowNoteReset": "{label} 已用 {percent}%,{reset} 重置",
		"balance.window.week": "周",
		"balance.window.days": "{n}天",
		"balance.window.hours": "{n}h",
		"balance.window.minutes": "{n}m",
		"balance.reset.today": "今天 {time}",
		"balance.reset.tomorrow": "明天 {time}",
		"balance.reset.dated": "{date} {weekday} {time}",
		"balance.reset.todayOnly": "今天",
		"balance.reset.tomorrowOnly": "明天",
		"balance.reset.dateOnly": "{date}",
		"queue.name": "任务",
		"queue.panelTitle": "派发任务队列",
		"queue.panelHeading": "派发队列",
		"queue.refresh": "刷新任务队列",
		"queue.running": "在跑 {n}",
		"queue.slotsHeading": "运行槽 · 按 agent",
		"queue.lane": "{agent} {used}/{max}",
		"queue.laneNoMax": "{agent} {used}",
		"queue.lanesTitle": "运行槽按 agent 分:每个 agent 只用自己的槽,互不挤占;排队看各自那一格",
		"queue.queued": "排队 {n}",
		"queue.memoryWait": "等内存 {n}",
		"queue.quotaWait": "等额度 {n}",
		"queue.retryWait": "等重试 {n}",
		"queue.idle": "没有在跑的任务",
		"queue.readFailed": "任务队列读取失败:{message}",
		"queue.staleWith": "刷新失败,显示最近一次: {message}",
		"queue.state.running": "运行中",
		"queue.state.runningSlot": "运行中 · 槽 {slot}",
		"queue.state.starting": "启动中",
		"queue.wait.lock": "等 {agent} 锁",
		"queue.wait.slot": "等 {agent} 运行槽",
		"queue.wait.memory": "等内存",
		"queue.wait.quota": "等额度 · {time} 续跑",
		"queue.wait.quotaNoTime": "等额度",
		"queue.wait.retry": "重试等待 · {time}",
		"queue.wait.retryNoTime": "重试等待",
		"queue.wait.later": "等待至 {time} 续跑",
		"queue.wait.laterNoTime": "延后等待",
		"queue.laterWait": "等续跑 {n}",
		"queue.meta": "{agent} · {model}",
		"queue.run": "已跑 {elapsed} · 第 {attempts} 次",
		"queue.stalls": "卡死 {n}",
		"queue.waitHeading": "排队 / 等待",
		"queue.noneRunning": "没有占用运行槽的任务",
		"queue.noneWaiting": "没有排队或等待的任务",
		"queue.recentHeading": "最近结束",
		"queue.waited": "首次排队 {time}",
		"queue.d.waited": "首次排队",
		"queue.waitUnknown": "排队耗时未记录",
		"queue.execution.ok": "执行完成",
		"queue.execution.failed": "执行失败",
		"queue.execution.cancelled": "已取消",
		"queue.execution.timeout": "已超时",
		"queue.execution.blocked": "执行受阻",
		"queue.execution.quota": "额度中止",
		"queue.execution.queued": "未启动",
		"queue.execution.unknown": "结果未明",
		"queue.report.DONE": "任务：完成",
		"queue.report.claimedDone": "任务：自报完成",
		"queue.report.PARTIAL": "任务：部分完成",
		"queue.report.BLOCKED": "任务：受阻",
		"queue.report.unknown": "任务：未报告",
		"queue.statusLegend": "前项是 runner 对执行过程的判决；“任务”是模型最终报告。执行完成但任务部分完成或受阻，表示机器运行正常、工作尚未做完。",
		"queue.patrol.waitSlot": "等空闲运行槽",
		"queue.patrol.giveWay": "让手工任务先行",
		"queue.patrol.memory": "内存不足，暂缓",
		"queue.patrol.memoryUnread": "读不到内存，暂缓",
		"queue.patrol.otherReason": "让路（原因见原始记录）",
		"queue.patrol.wrapUp": "收尾后让路",
		"queue.patrol.forTask": "等待中的任务 {id}",
		"queue.round.preempted": "让路取消",
		"queue.round.yielded": "让路收尾",
		"queue.round.name": "{round} · {axis}",
		"queue.round.candidate": "候选 {n}",
		"queue.round.digest": "汇总 {n}",
		"queue.round.comment": "补充 {n}",
		"queue.round.filed": "本轮提报：{what}",
		"queue.round.issueCount": "提报 {n}",
		"queue.round.openIssue": "查看提报 {issue}（新标签页）",
		"queue.patrol.remaining": "还剩 {time}",
		"queue.patrol.due": "已到计划时间",
		"queue.a.fullLog": "最近 80 行",
		"queue.a.fullLogTitle": "查看日志（内联最近 80 行，可打开完整文件）",
		"queue.a.logNoDir": "宿主未报告派发目录；更新插件并重启 dsh 后再看日志。",
		"queue.a.logInline80": "内联显示最近 80 行。",
		"queue.a.logNoSession": "此页没有会话，文件预览不可用；内联显示最近 80 行。",
		"queue.a.logNoService": "这个 dsh 没有文件预览；内联显示最近 80 行。",
		"queue.a.logPreviewFailed": "预览打不开：{message}；已显示最近 80 行。",
		"queue.a.openFullFile": "打开完整文件",
		"queue.chip.elapsed": "已跑 {time}",
		"queue.chip.took": "用时 {time}",
		"queue.chip.cost": "估算费用（按 API 价，非实际扣费）",
		"queue.chip.unpriced": "未定价",
		"queue.rhythm.done": "完成 {n}",
		"queue.rhythm.partial": "部分 {n}",
		"queue.rhythm.failed": "失败 {n}",
		"queue.rhythm.yielded": "让路 {n}",
		"queue.rhythm.unknown": "未明 {n}",
		"queue.coverage.title": "巡检覆盖",
		"queue.coverage.open": "打开巡检覆盖详情",
		"queue.coverage.back": "返回巡检",
		"queue.coverage.needsLook": "需要看一眼",
		"queue.coverage.byRotation": "按上次运行",
		"queue.coverage.openAreas": "{n} 个 area 有未决",
		"queue.coverage.openLenses": "{n} 个 lens 有未决",
		"queue.coverage.openNone": "无未决",
		"queue.coverage.openUnknown": "未决数未知",
		"signal.icon": "工作台",
		"signal.rowLabel": "工作台，{n} 件待处理，最旧 {time}",
		"time.minuteOne": "{n} 分钟",
		"time.minuteMany": "{n} 分钟",
		"time.hourOne": "{n} 小时",
		"time.hourMany": "{n} 小时",
		"time.hoursMinutes": "{h} 小时 {m} 分钟",
		"time.dayOne": "{n} 天",
		"time.dayMany": "{n} 天",
		"time.daysHours": "{d} 天 {h} 小时",
		"workbench.title": "工作台",
		"workbench.tab.aria": "工作台视图",
		"workbench.tab.tasks": "任务",
		"workbench.tab.providers": "提供方",
		"workbench.tab.overview": "概况",
		"workbench.sub.tasks": "待处理 {n} · 最早 {age}",
		"workbench.sub.providers": "{n} 个提供方 · {alerts} 告警",
		"workbench.sub.providersOne": "{n} 个提供方 · 1 告警",
		"workbench.sub.overview": "上轮 {time} · {n} 未决",
		"workbench.overview.patrol": "巡检",
		"workbench.overview.stats": "统计",
		"workbench.overview.lastRound": "最近轮次",
		"workbench.overview.coverage": "覆盖",
		"workbench.overview.unresolved": "未决",
		"workbench.overview.cadence": "节奏",
		"workbench.overview.areaCount": "area ×{n}",
		"workbench.overview.lensCount": "lens ×{n}",
		"workbench.overview.every": "每 {every} · 下次 {time}",
		"workbench.overview.noPatrol": "巡检还没跑过 · 下次计划 {time}",
		"workbench.overview.done": "完成 {n}",
		"workbench.overview.open": "部分或未完成 {n}",
		"workbench.overview.noData": "暂无用量数据",
		"workbench.overview.loading": "正在读取统计…",
		"workbench.overview.unavailable": "统计读取失败：{message}",
		"workbench.overview.history": "历史任务",
		"workbench.overview.historySummary": "{n} 条已结束",
		"workbench.history.limit": "仅显示宿主最近 5 条已结束任务；更早的运行不在此视图。",
		"workbench.history.costNote": "花费统一以美元显示，按 API 目录价估算。",
		"workbench.history.all": "打开任务队列",
		"workbench.history.empty": "还没有已结束的任务",
		"workbench.history.rowAria": "{title}，{state}，花费 {cost}",
		"workbench.history.today": "今天",
		"workbench.history.yesterday": "昨天",
		"workbench.provider.state.ok": "正常",
		"workbench.provider.state.warn": "接近上限",
		"workbench.provider.state.alert": "告警",
		"workbench.provider.state.exhausted": "已用尽",
		"workbench.provider.state.free": "免费",
		"workbench.provider.state.unknown": "数据不可用",
		"workbench.provider.balance": "余额 {amount}",
		"workbench.provider.credit": "赠 {amount}",
		"workbench.provider.pin": "置顶 {name}",
		"workbench.provider.unpin": "取消置顶 {name}",
		"workbench.provider.to": "至 {time}",
		"workbench.provider.noWindow": "无窗口 · 无余额",
		"workbench.overview.noHost": "此宿主没有统计接口",
		"workbench.tab.tasksAria": "任务，{n} 件待办",
		"workbench.tab.providersAria": "提供方，{n} 个异常",
		"workbench.tab.providersClear": "提供方，无异常",
		"workbench.tab.providersOne": "提供方，1 个异常",
		"workbench.refresh.tasks": "刷新巡检",
		"workbench.refresh.providers": "刷新额度",
		"workbench.provider.alert": "异常",
		"workbench.provider.alertAria": "提供方异常：{names}",
		"workbench.provider.alertCount": "{n} 个告警",
		"workbench.provider.alertCountOne": "1 个告警",
		"workbench.labelAlert": "工作台 · {alerts}",
		"workbench.provider.empty": "还没有配置 provider",
		"workbench.provider.emptyHint": "在 Settings 里添加 API Key",
		"workbench.provider.readFailed": "额度读取失败：{message}",
		"workbench.group.more": "还有 {n} 条 ›",
		"workbench.retry": "重试",
		"workbench.retryAdvice": "点「重试」或右上角刷新再试一次；仍失败请查看 dsh 日志。",
		"workbench.updated": "刚刚更新",
		"workbench.group.stuck": "卡住 {n}",
		"workbench.group.live": "活跃 {n}",
		"workbench.group.pendingOldest": "待处理 {n} · 最早 {age}",
		"workbench.groupBy.aria": "任务分组方式",
		"workbench.groupBy.status": "按状态",
		"workbench.groupBy.source": "按来源",
		"workbench.groupBy.other": "其他任务",
		"workbench.close": "关闭工作台，返回会话",
		"workbench.empty.title": "暂无待办",
		"workbench.empty.body": "需要处理的任务会出现在这里。",
		"workbench.empty.meta": "上次巡检 {time} · 无未决",
		"workbench.empty.metaUnknown": "还没有巡检记录",
		"workbench.fold.coverage": "巡检覆盖 {n} 个 area 有未决 ›",
		"workbench.fold.coverageUnknown": "巡检覆盖 未读 ›",
		"workbench.rowAria": "{title}，已等 {time}",
		"workbench.select": "选择一件任务",
		"workbench.info.none": "没有记录",
		"workbench.title.more": "展开完整标题",
		"workbench.title.less": "收起标题",
		"workbench.back": "返回队列",
		"workbench.back.overview": "返回概览",
		"queue.coverage.areas": "未决问题 · 按 area",
		"queue.coverage.areaNote": "按 issue 标签归属，不是巡检覆盖。",
		"queue.coverage.clear": "无未决",
		"queue.coverage.lenses": "轮次 · 按 lens",
		"queue.coverage.lensNote": "记录含失败/中断，不是代码覆盖率。",
		"queue.coverage.col.last": "上次",
		"queue.coverage.col.runs": "记录",
		"queue.coverage.col.open": "未决",
		"queue.coverage.records": "{n} 条轮次记录",
		"queue.coverage.rejected": "另有 {n} 条损坏未计",
		"queue.coverage.since": "自 {date} 起",
		"queue.coverage.issuesAt": "issue 快照 {date}",
		"queue.coverage.unreadable": "rounds.tsv 读不到或超出读取上限，轮次记录未知。",
		"queue.coverage.issuesUnreadable": "读不到 GitHub 的巡检 issue，未决数未知。",
		"queue.coverage.inventoryUnreadable": "读不到 lens/area 清单，下表可能不全。",
		"queue.coverage.unknown": "未知",
		"queue.coverage.notRecorded": "可读历史里没有记录（不等于没巡检过）",
		"queue.patrolHeading": "巡检",
		"queue.patrol.open": "打开巡检详情",
		"queue.patrol.back": "返回队列",
		"queue.patrolRound": "当前轮次 {round}",
		"queue.roundsHeading": "最近几轮",
		"queue.patrol.kpi.latest": "最近一轮",
		"queue.patrol.kpi.areas": "未决 area",
		"queue.patrol.kpi.lenses": "未决 lens",
		"queue.patrol.kpi.rounds": "轮次",
		"queue.patrol.kpi.roundsCaption": "最近记录",
		"queue.patrol.kpi.none": "还没有记录",
		"queue.patrol.kpi.noneOpen": "无未决",
		"queue.patrol.kpi.open": "有未决",
		"queue.patrol.kpi.unknown": "未决数未知",
		"queue.patrol.section.outcome": "结果",
		"queue.patrol.section.rounds": "轮次",
		"queue.patrol.section.coverage": "覆盖",
		"queue.patrol.section.rotation": "模型轮转",
		"queue.patrol.rotation.now": "本轮",
		"queue.patrol.rotation.last": "上一轮",
		"queue.patrol.rotation.pool": "自由池",
		"queue.patrol.rotation.poolEmpty": "自由池未配置",
		"queue.patrol.rotation.current": "轮转中",
		"queue.patrol.rotation.next": "下一个",
		"queue.patrol.rotation.none": "还没开跑",
		"queue.patrol.rotation.running": "运行中",
		"queue.patrol.rotation.waiting": "等下一轮",
		"queue.patrol.rotation.model": "模型",
		"queue.patrol.rotation.agent": "执行器",
		"queue.patrol.count.rounds": "{n} 轮",
		"queue.patrol.count.records": "{n} 条",
		"queue.patrol.running": "巡检运行中",
		"queue.patrol.yielding": "巡检让路中",
		"queue.patrol.waiting": "巡检等待下一轮",
		"queue.patrol.waitingUntil": "巡检 {time} 开下一轮",
		"queue.patrol.stopped": "巡检已停",
		"queue.patrol.unknown": "巡检状态未知",
		"queue.patrolState.running": "运行中",
		"queue.patrolState.yielding": "让路中",
		"queue.patrolState.waiting": "等下一轮",
		"queue.patrolState.waitingUntil": "{time} 开下一轮",
		"queue.patrolState.stopped": "已停",
		"queue.patrolState.unknown": "状态未知",
		"queue.duration.minutes": "{m} 分",
		"queue.duration.hours": "{h} 小时 {m} 分",
		"queue.ago.now": "刚刚",
		"queue.ago.minutes": "{m} 分钟前",
		"queue.ago.hours": "{h} 小时前",
		"queue.ago.days": "{d} 天前",
		"queue.wait.lockAt": "等 {agent} 锁 · 第 {n} 位",
		"queue.state.cancelling": "取消中",
		"queue.attempt": "第 {n} 次",
		"queue.slotCount": "槽 {used}/{max}",
		"queue.tag.running": "运行中",
		"queue.tag.runningSlot": "运行 · 槽 {slot}",
		"queue.tag.starting": "启动中",
		"queue.tag.cancelling": "取消中",
		"queue.tag.queued": "排队",
		"queue.tag.queuedAt": "排队 #{n}",
		"queue.tag.slot": "等运行槽",
		"queue.tag.memory": "等内存",
		"queue.tag.quota": "等额度",
		"queue.tag.retry": "重试等待",
		"queue.tag.later": "延后等待",
		"queue.fact.wakes": "{time} 续跑",
		"queue.fact.startedAt": "{time} 开始",
		"queue.fact.queuedAt": "{time} 起排队",
		"queue.chip.waiting": "已等 {time}",
		"queue.fallback": "fallback",
		"queue.patrolTag": "巡检",
		"queue.noRunnerApi": "无 RUNNER_API 2：不在排队顺序里，不能调整顺序或模型",
		"queue.holderOther": "锁被 {id} 占着",
		"queue.holderUnnamed": "锁被占着，但没有登记持有者（刚好在拿锁，或不是当前 runner 起的任务）",
		"queue.quotaHint": "额度用尽，{time} 恢复（{by} 触发）；其余任务等到那时再排",
		"queue.ops.missing": "ops 入口不可用，操作已停用：{error}",
		"queue.ops.skew": "ops 入口与仓库不一致（主机 {host} / 仓库 {repo}），运行 ops/host/install_task_queue_ops.sh",
		"queue.ops.version": "ops {v}",
		"queue.ops.footer": "ops {v} · runner api {runner}",
		"queue.ch.weixin": "微信",
		"queue.ch.telegram": "Telegram",
		"queue.notify.sent": "{ch} 已送达",
		"queue.notify.failed": "{ch} 失败",
		"queue.notify.planned": "{ch} 结束时通知",
		"queue.d.place": "排队",
		"queue.d.placeValue": "{agent} 队列第 {n} 位",
		"queue.d.protected": "已等满公平窗口，不会被插队",
		"queue.d.priorityValue": "优先级 {n}",
		"queue.d.queued": "开始排队",
		"queue.d.notify": "通知",
		"queue.d.notifyNone": "不通知",
		"queue.d.runner": "Runner",
		"queue.d.session": "会话",
		"queue.d.fallbackFrom": "请求 {model}，已切换",
		"queue.d.effortDefault": "默认",
		"queue.a.top": "置顶",
		"queue.a.up": "上移",
		"queue.a.upOf": "上移 {name}",
		"queue.a.down": "下移",
		"queue.a.model": "换模型",
		"queue.a.wrapup": "体面收尾",
		"queue.a.wrapupTitle": "排队一条收尾指令：做完当前一步后提交已完成的部分并输出 STATUS",
		"queue.a.cancel": "取消",
		"queue.a.cancelConfirm": "确认取消",
		"queue.a.retry": "重试",
		"queue.a.log": "日志",
		"queue.a.save": "保存",
		"queue.a.close": "关闭",
		"queue.a.modelHint": "下一次尝试生效；正在跑的这一步不受影响。",
		"queue.a.cancelQueued": "它还没开始：取消没有损失。再点一次确认。",
		"queue.a.cancelSleeping": "它在等额度/重试：取消后不再续跑，会话保留可 resume。再点一次确认。",
		"queue.a.cancelRunning": "它正在跑：本轮进度会丢；会话 {session} 可用 --resume 续。再点一次确认。",
		"queue.a.dismissConfirm": "保留原状",
		"queue.a.reading": "读取中…",
		"queue.a.readFailed": "读取失败：{message}",
		"queue.r.failed": "没成功：{message}",
		"queue.r.cancelledQueued": "已取消（尚未开始，无损失）",
		"queue.r.cancelledRunning": "已停止，本轮进度已丢；续跑：{resume}",
		"queue.r.cancelledNoSession": "已停止（还没有会话可续）",
		"queue.r.priority": "现在排第 {n} 位（共 {total}）",
		"queue.r.model": "下一次尝试：{model} · {effort}",
		"queue.r.retry": "已作为新任务续跑：{id}",
		"queue.r.wrapup": "收尾指令已排队：当前一步结束后送达",
		"queue.back": "返回额度与队列",
		"queue.d.open": "查看任务详情",
		"queue.d.live": "进行中",
		"queue.d.ended": "已结束",
		"queue.d.agent": "Agent",
		"queue.d.model": "模型",
		"queue.d.started": "开始",
		"queue.d.elapsed": "已运行",
		"queue.d.took": "用时",
		"queue.d.endedAt": "结束",
		"queue.d.resumes": "续跑",
		"queue.d.attempts": "尝试次数",
		"queue.d.stalls": "判卡死",
		"queue.d.stallsValue": "{n} 次(静默无进展,已自动重试)",
		"queue.d.latest": "最近事件",
		"queue.d.id": "任务 ID",
		"queue.d.summary": "结果摘要",
		"queue.d.noSummary": "没有留下结果摘要",
		"panel.title": "额度 · 队列",
		"panel.aria": "各 provider 的额度与派发队列",
		"panel.back": "返回侧栏",
		"panel.refresh": "刷新额度与队列",
		"panel.activeHeading": "进行中",
		"panel.quotaHeading": "额度",
		"panel.digest.idle": "空闲",
		"panel.digest.allClear": "额度正常",
		"panel.digest.patrolFailStreak": "巡检连败 {n} 轮",
		"panel.digest.opsProblem": "ops 异常",
		"panel.patrol.rhythm": "近 {n} 轮：{summary}",
		"panel.patrol.streak": "{state} ×{n}",
		"panel.patrol.streakLatest": "最近 {time}",
		"panel.patrol.streakSpan": "最近 {latest}（至 {oldest}）",
		"panel.patrol.streakAvg": "均 {time}",
		"panel.plan.anthropic": "Anthropic 订阅",
		"panel.plan.chatgpt": "ChatGPT 订阅",
		"panel.plan.freePool": "无 provider · 免费池",
		"panel.plan.gemini": "Gemini 订阅",
		"balance.staleMinutes": "刷新失败，显示 {minutes} 分钟前的读数",
		"panel.plan.deepseek": "本机 API 账户",
		"panel.plan.minimax": "Token Plan · 源：OpenClaw 配置",
		"panel.pool": "池 {current} → 下一个 {next}",
		"panel.poolOrder": "（表序）",
		"panel.poolSize": "池内 {n} 个",
		"panel.poolSwap": "{n} 个免费模型同档互替",
		"panel.poolUnread": "池文件未读到（需 host 半边新版，重启 dsh 后可见）",
		"queue.verdict.done": "完成",
		"queue.verdict.partial": "部分完成",
		"queue.verdict.blocked": "受阻",
		"queue.verdict.failed": "失败",
		"queue.verdict.timeout": "超时",
		"queue.verdict.cancelled": "已取消",
		"queue.verdict.quota": "额度中止",
		"queue.verdict.noReport": "无报告",
		"queue.verdict.notStarted": "未启动",
		"queue.verdict.unknown": "未明",
		"queue.fallbackMark": "回退",
		"queue.fallbackTitle": "回退：请求的是 {requested}",
		"queue.chip.free": "免费",
		"queue.notify.unknown": "{ch} 无回执",
		"queue.receiptLegend": "以 runner 写入 result.env 的回执为准（openclaw 发送成功/失败）；无回执 = 未知，不当作已送达",
		"panel.q.idle": "闲",
		"panel.q.run": "运行 {n}",
		"panel.q.queued": "排队 {n}",
		"panel.q.quota": "等额度 {n}",
		"panel.q.wait": "等待 {n}",
		"panel.free": "免费",
		"panel.staleAt": "刷新失败（{message}），显示 {time} 的读数",
		"panel.openGroup": "打开 {name} 的额度与队列",
		"panel.railTitle": "额度 · 队列：{summary}",
		"panel.warn": "有窗口到阈值或有任务在睡额度",
		"panel.queueLoading": "正在读取派发队列…",
		"panel.queueUnavailable": "此主机没有派发队列；额度仍可查看。",
		"panel.noSources": "没有可显示的额度或派发来源。",
		"queue.wait.quotaBoth": "等到 {time}（窗口 {reset} +{pad}m 缓冲）",
		"queue.wait.quotaNoWindow": "等到 {time}（窗口重置时刻未读到）",
		"queue.d.cost": "花费",
		"queue.d.costFree": "免费（opencode 免费池）",
		"queue.d.costUnpriced": "—（该模型没有价目，不估）",
		"queue.d.costLive": "截至上一次尝试结束",
		"queue.d.tokens": "Tokens",
		"queue.d.deadline": "截止",
		"queue.a.confirmLabel": "确认 {label}",
		"queue.a.brief": "任务书",
		"queue.a.briefTitle": "在右侧文件预览打开 prompt.md（只读）",
		"queue.a.deadline": "截止 +2h",
		"queue.a.attempts": "重试 +1",
		"queue.a.resumes": "续跑 +1",
		"queue.a.deadlineShort": "+2h",
		"queue.a.attemptsShort": "+1",
		"queue.a.resumesShort": "+1",
		"queue.a.deadlineConfirm": "延长 deadline 2 小时：该任务占用队列的时间变长（上限：派发 + 72h）。{when} 再点一次确认。",
		"queue.a.attemptsConfirm": "多给一次失败/卡死重试：再失败会多跑一轮。{when} 再点一次确认。",
		"queue.a.resumesConfirm": "多给一次额度续跑：每次都会重放会话上下文，有成本（缓存读）。{when} 再点一次确认。",
		"queue.a.whenNow": "它在排队/等待：几秒内生效。",
		"queue.a.whenNext": "它在跑：本次尝试的时限不变，下一次尝试起生效。",
		"queue.a.budgetOld": "这个任务的 runner 是 api {api}：deadline 与重试预算在启动时定死，改了不会生效（api 3 起的任务才支持）。",
		"queue.timeline.heading": "进展时间线",
		"queue.timeline.source": "按已有记录的时间排列，旧任务可能缺少部分事件。",
		"queue.timeline.older": "本机队列 ops 尚未更新，暂时没有时间线。",
		"queue.timeline.missing": "运行日志缺失，只能显示已有记录。",
		"queue.timeline.cut": "部分历史未显示：日志 {bytes} 字节、事件 {count} 条；操作记录也可能截断。完整记录请打开日志与任务目录。",
		"queue.timeline.empty": "没有带时间的事件记录。",
		"queue.timeline.created": "派发",
		"queue.timeline.started": "启动",
		"queue.timeline.ended": "结束",
		"queue.timeline.lock_wait": "等待执行锁",
		"queue.timeline.lock_acquired": "取得执行锁",
		"queue.timeline.slot_wait": "等待执行槽",
		"queue.timeline.slot_acquired": "取得执行槽",
		"queue.timeline.memory_wait": "等待主机资源",
		"queue.timeline.queue": "队列顺序",
		"queue.timeline.attempt": "开始尝试",
		"queue.timeline.attempt_end": "尝试结束",
		"queue.timeline.quota": "等待额度",
		"queue.timeline.retry_wait": "等待重试",
		"queue.timeline.stall": "看门狗判定停滞",
		"queue.timeline.append_submitted": "追加提交",
		"queue.timeline.append_delivered": "投递追加",
		"queue.timeline.append_resume": "继续追加指令",
		"queue.timeline.append_dropped": "追加未投递",
		"queue.timeline.change": "设置变更",
		"queue.timeline.notification": "最新通知回执",
		"queue.brief.heading": "任务书与追加",
		"queue.brief.prompt": "任务书 prompt.md · {kb} KB",
		"queue.brief.append": "追加 #{number} · {stamp}",
		"queue.brief.delivered": "已投递",
		"queue.brief.pending": "待投递",
		"queue.brief.undelivered": "未投递（任务已结束，指令未生效）",
		"queue.brief.big": "原文 {kb} KB（预览里是完整文件；ops 读数已截断到 64 KB）",
		"queue.brief.noSession": "此页没有会话，文件预览不可用；内容已在本页内联显示。文件：{path}",
		"queue.brief.noService": "这个 dsh 没有文件预览；内容已在本页内联显示。文件：{path}",
		"queue.brief.noDir": "插件 host 半边是旧版，没有告诉任务目录在哪；重启 dsh 后才能打开任务书。",
		"queue.brief.failed": "预览打不开：{message}。文件：{path}",
		"queue.brief.opened": "已在右侧预览打开 {file}",
		"queue.brief.appendFull": "展开全文",
		"queue.brief.openFull": "打开完整文件",
		"queue.brief.appendTruncated": "内联只到上限，完整文件见链接。",
		"queue.d.sec.run": "运行设置",
		"queue.d.sec.allowance": "额度",
		"queue.d.sec.time": "时间",
		"queue.d.sec.usage": "用量",
		"queue.d.sec.end": "结束任务",
		"queue.d.sec.again": "再跑一次",
		"queue.d.sec.raw": "原始记录",
		"queue.d.region": "{name} 的详情",
		"queue.a.viewGroup": "查看（只读）",
		"queue.a.confirm": "确认",
		"queue.d.notRecorded": "未记录",
		"queue.d.retries": "重试",
		"queue.d.quotaResumes": "额度续跑",
		"queue.d.usedOf": "已用 {used} / {max}",
		"queue.d.slotOf": "槽 {slot} / {max}",
		"queue.d.slotValue": "槽 {slot}",
		"queue.d.source": "额度来源",
		"queue.d.windows": "窗口",
		"queue.d.pool": "免费池",
		"queue.d.quotaOut": "额度用尽",
		"queue.d.costFreeShort": "免费",
		"queue.d.costEstimate": "按 API 价估算，非实际扣费",
		"queue.d.tokensTotal": "共 {total}",
		"queue.d.tokensSplit": "输入 {in} · 缓存写 {w} · 缓存读 {r} · 输出 {out}",
		"queue.brief.needsHost": "追加列表要等插件 host 半边更新（需重启 dsh）；任务书本身可以打开。",
		"queue.brief.none": "没有追加",
		"queue.brief.readOnly": "只读：要改请用 dispatch.sh append（运行中加 --queue）",
		"queue.r.needsHost": "主机上的插件 host 半边是旧版，这个动作要重启 dsh 后才可用。",
		"stats.command": "派发任务与 token 统计（默认近 7 天，巡检不计）",
		"stats.title": "派发统计",
		"stats.cardTitle": "统计",
		"stats.window.days": "近 {n} 天",
		"stats.window.since": "{date} 起",
		"stats.window.all": "全部",
		"stats.window.patrol": "{window}（含巡检）",
		"stats.tasks": "{n} 项",
		"stats.tokens": "token {tokens}",
		"stats.costEstimate": "API {cost}",
		"stats.free": "免费",
		"stats.costUnpricedCount": "+{n} 未估价",
		"stats.costNoRunCount": "未起跑 {n}",
		"stats.costUsdNote": "≈ {cost} · USD 计价（API 目录价估算，不是实际扣费）",
		"stats.costZero": "{cost} · 已知零花费：任务有 token/花费记录且 COST_USD=0.00（不是缺数据）",
		"stats.metric.tasks": "任务",
		"stats.metric.tokens": "token",
		"stats.metric.cost": "API 估价",
		"stats.card.done": "完成 {done}/{settled}",
		"stats.card.live": "进行中 {n}",
		"stats.partial": "部分 {n}",
		"stats.unfinished": "未完成 {n}",
		"stats.live": "{n} 进行中",
		"stats.open": "打开统计",
		"stats.back": "返回队列",
		"stats.cardAria": "{title} · {window} · {tasks} · {tokens} · API {cost} · 完成 {done}/{settled} · 部分 {partial} · 未完成 {unfinished} · {open}",
		"stats.reading": "读取统计…",
		"stats.retry": "重试",
		"stats.tokenHeading": "Token / API 估价",
		"stats.doneHeading": "完成情况",
		"stats.agentsHeading": "按执行器",
		"stats.agentsSub": "Token / API 估价 · 完成情况",
		"stats.chart.title": "每日 token · 按 provider",
		"stats.chart.sub": "柱是 provider 堆叠 · 总高度 = 当天总计",
		"stats.chart.zero": "{n} 天没有任务，按 0 计（不是缺数据）",
		"stats.chart.unknown": "{n} 个任务未记录 token；柱是下界",
		"stats.chart.unknownShort": "{n} 个未记录",
		"stats.chart.aria": "每日 token：{days}；总计 {total}{unknown}。柱是 provider 堆叠，柱高是当天总计。",
		"stats.legend.done": "完成",
		"stats.legend.partial": "部分",
		"stats.legend.unfinished": "未完成",
		"stats.legend.live": "进行中",
		"stats.table.agent": "Agent",
		"stats.table.settled": "已结束",
		"stats.table.done": "完成",
		"stats.table.doneSettled": "完成/已结束",
		"stats.table.partial": "部分",
		"stats.table.unfinished": "未完成",
		"stats.table.tokens": "token · API 估价",
		"stats.title.count": "{n} 项",
		"stats.title.countLive": "{n} 项（进行中 {live}）",
		"stats.table.total": "合计",
		"stats.empty": "这段时间没有已结束的任务。",
		"stats.unavailable": "统计读取失败：{message}",
		"stats.headline.failed": "{window} · 读取失败",
		"stats.note.cost": "API 估价非订阅额度",
		"stats.usage": "用法：/dispatch-stats [7d|30d|all|YYYY-MM-DD] [patrol] [plain]（默认近 7 天，巡检不计；plain 用条形降级）",
		"stats.costTitle": "按任务结束时冻结的 token，以 API 目录价估算；不是订阅额度消耗"
	},
	en: {
		"action.buy": "Buy",
		"action.add": "Add",
		"action.trim": "Trim",
		"action.sell": "Sell",
		"action.cut": "Cut",
		"action.hold": "Hold",
		"action.trim_on_rebound": "Trim on rebound",
		"action.t_only": "T+0 only",
		"action.add_only_on_trigger": "Add on trigger",
		"action.reject": "No add",
		"action.watch": "Watch",
		"action.abstain": "Abstain",
		"driver.technical": "Technical",
		"driver.fundamental": "Fundamental",
		"driver.sentiment": "Sentiment",
		"driver.mixed": "Mixed",
		"driver.risk_rule": "Risk rule",
		"driver.catalyst": "Catalyst",
		"driver.influencer": "Influencer",
		"driver.macro": "Macro",
		"driver.peer": "Peer",
		"exe.followed": "Followed the plan",
		"exe.not_followed": "Did not follow",
		"exe.unknown": "Unmarked",
		"align.same": "Same side as plan",
		"align.opposite": "Against the plan",
		"align.other": "Plan was not a trade",
		"emo.fomo": "FOMO",
		"emo.revenge": "Revenge",
		"emo.averaging_down": "Averaging down",
		"emo.fear": "Fear",
		"emo.euphoria": "Euphoria",
		"emo.calm": "Calm",
		"emo.mixed": "Mixed",
		"filter.all": "All",
		"filter.miss": "No plan that day",
		"filter.unverified": "Plan unverified",
		"filter.sold": "Sell reviews",
		"filter.dec": "Had a plan",
		"t1.up": "up",
		"t1.down": "down",
		"t1.soldEarly": "sold too early",
		"t1.soldRight": "sold well",
		"t1.flat": "flat",
		"time.today": "today",
		"time.yesterday": "yesterday",
		"time.daysAgo": "{days}d ago",
		"time.date": "{month}/{day}",
		"time.weekday.0": "Sun",
		"time.weekday.1": "Mon",
		"time.weekday.2": "Tue",
		"time.weekday.3": "Wed",
		"time.weekday.4": "Thu",
		"time.weekday.5": "Fri",
		"time.weekday.6": "Sat",
		"trace.title": "Decision trace",
		"trace.subtitle": "A real fill + the plan written at the time + the official close",
		"trace.staleSuffix": " · refresh failed, showing the previous snapshot",
		"trace.unreadable": "Could not read the workspace's portfolio.json (CLAWOCK_WORKSPACE does not point at a clawock workspace, or the ledger does not parse) — this is not an empty ledger",
		"trace.titleWithPlan": "Decision trace · {date}",
		"trace.titleNoPlan": "Decision trace · no plan that day",
		"trace.titleLedgerUnavailable": "Decision trace · plan unverified",
		"trace.ledgerUnavailable": "Decision ledger could not be read or parsed",
		"trace.planThen": "The plan at the time",
		"trace.noPlanRecord": "No plan recorded for this ticker that day",
		"trace.realFill": "Real fill",
		"trace.t1Close": "T+1 close",
		"trace.t1Pending": "T+1 unjudged",
		"trace.reconstructedFill": "Opening lot (held before the ledger, no fill)",
		"trace.t1Reconstructed": "Opening lot · no T+1",
		"trace.unpaired": "No plan for this ticker within ±3 days in the decision ledger: the fill is real, the thinking left no record.",
		"trace.sharesAt": " shares @ ",
		"trace.shares": " shares",
		"trace.confidence": " · confidence ",
		"trace.trigger": "Trigger: ",
		"trace.selfGrade": "Ledger self-grade: ",
		"trace.realized": "Realized on this fill",
		"trace.pnl": "P&L on this fill",
		"trace.openPosition": "Open · P&L unavailable",
		"trace.closedPosition": "Position closed",
		"trace.floating": "This position is floating ({ticker} whole book, not this fill)",
		"trace.why": "Why ",
		"trace.emotion": "Emotion ",
		"trace.note": "Note ",
		"trace.holding": "Position",
		"trace.opposite": "Against plan",
		"trace.market.hk": "HK",
		"trace.market.us": "US",
		"trace.partial": "partial total",
		"trace.omittedTrades": "{count} trade rows unreadable",
		"trace.realizedUsd": "Realized (USD equivalent)",
		"trace.realizedUsdNoRate": "Realized (USD equivalent · HKD unconverted)",
		"trace.t1Tally": "T+1 sold-early/sold-well/flat · {rated}/{sells} sells judged",
		"trace.t1Sideless": " · {sideless} with no side",
		"trace.matched": "Had a plan that day",
		"trace.reversed": " · {reversed} against plan",
		"trace.more": "Show {fills} earlier fills",
		"trace.less": "Collapse to the latest {groups} groups",
		"trace.empty": "No fill matches this filter",
		"trace.fillCount": "{count} fills",
		"trace.placeholderCount": "Opening placeholders ({count})",
		"trace.dateUnknown": "Unknown date",
		"balance.loading": "Loading balance",
		"balance.unconfigured": "Not set",
		"balance.unconfiguredKey": "No API key configured",
		"balance.fetchFailed": "Balance unavailable",
		"balance.windowsUsed": "Quota windows in use",
		"balance.used": "used",
		"balance.usedValue": "{percent} used",
		"balance.apiBalance": "API balance",
		"balance.balanceShort": "balance",
		"balance.staleShort": "stale",
		"balance.granted": "Granted ",
		"balance.toppedUp": "Topped up ",
		"balance.insufficient": "The provider reports insufficient balance",
		"balance.staleWith": "Refresh failed, showing the last reading: {message}",
		"balance.stale": "Refresh failed, showing the last reading",
		"balance.staleAt": "Refresh failed; showing the reading of {time}",
		"balance.windowAt": "A window is at {percent}% used",
		"balance.lowMoney": "Balance low, below the {amount} threshold",
		"balance.panelTitle": "Model service balances",
		"balance.panelHeading": "API balance",
		"balance.refreshAll": "Refresh all balances",
		"balance.refreshNow": "Refresh now",
		"balance.readFailed": "Balance read failed: {message}",
		"balance.reading": "Reading balances…",
		"balance.noProviders": "No balance source is available",
		"balance.otherProviders": "(click for other services)",
		"balance.unknownError": "unknown error",
		"balance.windowNote": "{label} {percent}% used",
		"balance.windowNoteReset": "{label} {percent}% used, resets {reset}",
		"balance.window.week": "week",
		"balance.window.days": "{n}d",
		"balance.window.hours": "{n}h",
		"balance.window.minutes": "{n}m",
		"balance.reset.today": "today {time}",
		"balance.reset.tomorrow": "tomorrow {time}",
		"balance.reset.dated": "{date} {weekday} {time}",
		"balance.reset.todayOnly": "today",
		"balance.reset.tomorrowOnly": "tomorrow",
		"balance.reset.dateOnly": "{date}",
		"queue.name": "Tasks",
		"queue.panelTitle": "Dispatch task queue",
		"queue.panelHeading": "Dispatch queue",
		"queue.refresh": "Refresh the task queue",
		"queue.running": "{n} running",
		"queue.slotsHeading": "Run slots · per agent",
		"queue.lane": "{agent} {used}/{max}",
		"queue.laneNoMax": "{agent} {used}",
		"queue.lanesTitle": "Run slots are per agent: each agent only uses its own, so a queue is about that agent alone",
		"queue.queued": "{n} queued",
		"queue.memoryWait": "{n} waiting on memory",
		"queue.quotaWait": "{n} waiting on quota",
		"queue.retryWait": "{n} waiting to retry",
		"queue.idle": "No task running",
		"queue.readFailed": "Task queue read failed: {message}",
		"queue.staleWith": "Refresh failed, showing the last read: {message}",
		"queue.state.running": "running",
		"queue.state.runningSlot": "running · slot {slot}",
		"queue.state.starting": "starting",
		"queue.wait.lock": "waiting for the {agent} lock",
		"queue.wait.slot": "waiting for a {agent} run slot",
		"queue.wait.memory": "waiting for memory",
		"queue.wait.quota": "quota wait · resumes {time}",
		"queue.wait.quotaNoTime": "quota wait",
		"queue.wait.retry": "retry wait · {time}",
		"queue.wait.retryNoTime": "retry wait",
		"queue.wait.later": "waiting to resume at {time}",
		"queue.wait.laterNoTime": "waiting to resume",
		"queue.laterWait": "{n} waiting to resume",
		"queue.meta": "{agent} · {model}",
		"queue.run": "{elapsed} · attempt {attempts}",
		"queue.stalls": "{n} stalled",
		"queue.waitHeading": "Queued / waiting",
		"queue.noneRunning": "No task holds a slot",
		"queue.noneWaiting": "Nothing queued or waiting",
		"queue.recentHeading": "Recently ended",
		"queue.waited": "first queue wait {time}",
		"queue.d.waited": "Queue wait",
		"queue.waitUnknown": "queue wait not recorded",
		"queue.execution.ok": "Execution complete",
		"queue.execution.failed": "Execution failed",
		"queue.execution.cancelled": "Cancelled",
		"queue.execution.timeout": "Timed out",
		"queue.execution.blocked": "Execution blocked",
		"queue.execution.quota": "Stopped on quota",
		"queue.execution.queued": "Never started",
		"queue.execution.unknown": "Result unknown",
		"queue.report.DONE": "Task: complete",
		"queue.report.claimedDone": "Task: reports complete",
		"queue.report.PARTIAL": "Task: partial",
		"queue.report.BLOCKED": "Task: blocked",
		"queue.report.unknown": "Task: no report",
		"queue.statusLegend": "The first status is the runner’s execution verdict. “Task” is the model’s final report. Execution can complete while the task remains partial or blocked.",
		"queue.patrol.waitSlot": "Waiting for a free run slot",
		"queue.patrol.giveWay": "Giving way to manual tasks",
		"queue.patrol.memory": "Low memory, deferred",
		"queue.patrol.memoryUnread": "Memory unreadable, deferred",
		"queue.patrol.otherReason": "Giving way (reason in the raw log)",
		"queue.patrol.wrapUp": "Wrapping up to give way",
		"queue.patrol.forTask": "Waiting task {id}",
		"queue.round.preempted": "Cancelled to give way",
		"queue.round.yielded": "Wrapped up to give way",
		"queue.round.name": "{round} · {axis}",
		"queue.round.candidate": "{n} candidates",
		"queue.round.digest": "digest {n}",
		"queue.round.comment": "{n} added",
		"queue.round.filed": "filed this round: {what}",
		"queue.round.issueCount": "{n} filed",
		"queue.round.openIssue": "Open finding {issue} (new tab)",
		"queue.patrol.remaining": "{time} remaining",
		"queue.patrol.due": "scheduled time reached",
		"queue.a.fullLog": "Last 80 lines",
		"queue.a.fullLogTitle": "View the log (last 80 lines inline; open the full file)",
		"queue.a.logNoDir": "The host did not report the dispatch directory; update the plugin and restart dsh before viewing the log.",
		"queue.a.logInline80": "The last 80 lines are shown inline.",
		"queue.a.logNoSession": "This page has no conversation, so the file preview is unavailable; the last 80 lines are shown inline.",
		"queue.a.logNoService": "This dsh has no file preview; the last 80 lines are shown inline.",
		"queue.a.logPreviewFailed": "The preview could not open: {message}; the last 80 lines are shown inline.",
		"queue.a.openFullFile": "Open full file",
		"queue.chip.elapsed": "running {time}",
		"queue.chip.took": "took {time}",
		"queue.chip.cost": "Estimate at API prices, not a bill",
		"queue.chip.unpriced": "unpriced",
		"queue.rhythm.done": "{n} done",
		"queue.rhythm.partial": "{n} partial",
		"queue.rhythm.failed": "{n} failed",
		"queue.rhythm.yielded": "{n} yielded",
		"queue.rhythm.unknown": "{n} unknown",
		"queue.coverage.title": "Patrol coverage",
		"queue.coverage.open": "Open patrol coverage",
		"queue.coverage.back": "Back to patrol",
		"queue.coverage.needsLook": "Needs a look",
		"queue.coverage.byRotation": "By last run",
		"queue.coverage.openAreas": "{n} areas with open issues",
		"queue.coverage.openLenses": "{n} lenses with open issues",
		"queue.coverage.openNone": "nothing open",
		"queue.coverage.openUnknown": "open counts unknown",
		"signal.icon": "Workbench",
		"signal.rowLabel": "Workbench, {n} pending, oldest {time}",
		"time.minuteOne": "{n} minute",
		"time.minuteMany": "{n} minutes",
		"time.hourOne": "{n} hour",
		"time.hourMany": "{n} hours",
		"time.hoursMinutes": "{h}h {m}m",
		"time.dayOne": "{n} day",
		"time.dayMany": "{n} days",
		"time.daysHours": "{d}d {h}h",
		"workbench.title": "Workbench",
		"workbench.tab.aria": "Workbench views",
		"workbench.tab.tasks": "Tasks",
		"workbench.tab.providers": "Providers",
		"workbench.tab.overview": "Overview",
		"workbench.sub.tasks": "Needs attention {n} · oldest {age}",
		"workbench.sub.providers": "{n} providers · {alerts} alerts",
		"workbench.sub.providersOne": "{n} providers · 1 alert",
		"workbench.sub.overview": "last {time} · {n} unresolved",
		"workbench.overview.patrol": "Patrol",
		"workbench.overview.stats": "Stats",
		"workbench.overview.lastRound": "Last round",
		"workbench.overview.coverage": "Coverage",
		"workbench.overview.unresolved": "Unresolved",
		"workbench.overview.cadence": "Cadence",
		"workbench.overview.areaCount": "area ×{n}",
		"workbench.overview.lensCount": "lens ×{n}",
		"workbench.overview.every": "every {every} · next {time}",
		"workbench.overview.noPatrol": "Patrol hasn't run yet · next {time}",
		"workbench.overview.done": "Done {n}",
		"workbench.overview.open": "Partial or unfinished {n}",
		"workbench.overview.noData": "No usage data yet",
		"workbench.overview.loading": "Loading stats…",
		"workbench.overview.unavailable": "Could not read stats: {message}",
		"workbench.overview.history": "History",
		"workbench.overview.historySummary": "{n} ended",
		"workbench.history.limit": "Only the host's latest 5 ended tasks; older runs are not in this view.",
		"workbench.history.costNote": "Costs are estimated in USD using API list prices.",
		"workbench.history.all": "Open task queue",
		"workbench.history.empty": "No ended tasks yet",
		"workbench.history.rowAria": "{title}, {state}, cost {cost}",
		"workbench.history.today": "Today",
		"workbench.history.yesterday": "Yesterday",
		"workbench.provider.state.ok": "OK",
		"workbench.provider.state.warn": "Near limit",
		"workbench.provider.state.alert": "Alert",
		"workbench.provider.state.exhausted": "Exhausted",
		"workbench.provider.state.free": "Free",
		"workbench.provider.state.unknown": "Unavailable",
		"workbench.provider.balance": "balance {amount}",
		"workbench.provider.credit": "credit {amount}",
		"workbench.provider.pin": "Pin {name} first",
		"workbench.provider.unpin": "Unpin {name}",
		"workbench.provider.to": "to {time}",
		"workbench.provider.noWindow": "no window · no balance",
		"workbench.overview.noHost": "This host has no stats endpoint",
		"workbench.tab.tasksAria": "Tasks, {n} pending",
		"workbench.tab.providersAria": "Providers, {n} alerts",
		"workbench.tab.providersClear": "Providers, no alerts",
		"workbench.tab.providersOne": "Providers, 1 alert",
		"workbench.refresh.tasks": "Refresh patrol",
		"workbench.refresh.providers": "Refresh allowances",
		"workbench.provider.alert": "Alert",
		"workbench.provider.alertAria": "Provider alert: {names}",
		"workbench.provider.alertCount": "{n} alerts",
		"workbench.provider.alertCountOne": "1 alert",
		"workbench.labelAlert": "Workbench · {alerts}",
		"workbench.provider.empty": "No providers configured yet",
		"workbench.provider.emptyHint": "Add an API key in Settings",
		"workbench.provider.readFailed": "Could not read allowances: {message}",
		"workbench.group.more": "{n} more ›",
		"workbench.retry": "Retry",
		"workbench.retryAdvice": "Tap Retry or Refresh at the top right to try again; if it still fails, check the DSH logs.",
		"workbench.updated": "Updated just now",
		"workbench.group.stuck": "Stuck {n}",
		"workbench.group.live": "Active {n}",
		"workbench.group.pendingOldest": "Needs attention {n} · oldest {age}",
		"workbench.groupBy.aria": "Group tasks by",
		"workbench.groupBy.status": "Status",
		"workbench.groupBy.source": "Source",
		"workbench.groupBy.other": "Other tasks",
		"workbench.close": "Close workbench and return to the conversation",
		"workbench.empty.title": "Nothing to do",
		"workbench.empty.body": "Tasks that need work appear here.",
		"workbench.empty.meta": "Last patrol {time} · nothing open",
		"workbench.empty.metaUnknown": "No patrol recorded yet",
		"workbench.fold.coverage": "Patrol coverage: {n} areas open ›",
		"workbench.fold.coverageUnknown": "Patrol coverage: unread ›",
		"workbench.rowAria": "{title}, waited {time}",
		"workbench.select": "Select a task",
		"workbench.info.none": "Not recorded",
		"workbench.title.more": "Show full title",
		"workbench.title.less": "Collapse title",
		"workbench.back": "Back to queue",
		"workbench.back.overview": "Back to overview",
		"queue.coverage.areas": "Open issues · by area",
		"queue.coverage.areaNote": "Issue labels, not patrol coverage.",
		"queue.coverage.clear": "None open",
		"queue.coverage.lenses": "Rounds · by lens",
		"queue.coverage.lensNote": "Runs include failed/interrupted; not code coverage.",
		"queue.coverage.col.last": "last",
		"queue.coverage.col.runs": "runs",
		"queue.coverage.col.open": "open",
		"queue.coverage.records": "{n} round records",
		"queue.coverage.rejected": "{n} more malformed, not counted",
		"queue.coverage.since": "since {date}",
		"queue.coverage.issuesAt": "issues as of {date}",
		"queue.coverage.unreadable": "rounds.tsv is unreadable or over the read limit; round records unknown.",
		"queue.coverage.issuesUnreadable": "GitHub patrol issues unreadable; open counts unknown.",
		"queue.coverage.inventoryUnreadable": "Lens/area inventory unreadable; the tables may be incomplete.",
		"queue.coverage.unknown": "unknown",
		"queue.coverage.notRecorded": "Not in the readable history (which does not mean never inspected)",
		"queue.patrolHeading": "Patrol",
		"queue.patrol.open": "Open patrol details",
		"queue.patrol.back": "Back to the queue",
		"queue.patrolRound": "current round {round}",
		"queue.roundsHeading": "Recent rounds",
		"queue.patrol.kpi.latest": "Latest round",
		"queue.patrol.kpi.areas": "Open areas",
		"queue.patrol.kpi.lenses": "Open lenses",
		"queue.patrol.kpi.rounds": "Rounds",
		"queue.patrol.kpi.roundsCaption": "recent records",
		"queue.patrol.kpi.none": "no records",
		"queue.patrol.kpi.noneOpen": "nothing open",
		"queue.patrol.kpi.open": "open",
		"queue.patrol.kpi.unknown": "unknown",
		"queue.patrol.section.outcome": "Outcome",
		"queue.patrol.section.rounds": "Rounds",
		"queue.patrol.section.coverage": "Coverage",
		"queue.patrol.section.rotation": "Model rotation",
		"queue.patrol.rotation.now": "This round",
		"queue.patrol.rotation.last": "Last round",
		"queue.patrol.rotation.pool": "Free pool",
		"queue.patrol.rotation.poolEmpty": "No free-pool file",
		"queue.patrol.rotation.current": "in rotation",
		"queue.patrol.rotation.next": "next",
		"queue.patrol.rotation.none": "Not running",
		"queue.patrol.rotation.running": "running",
		"queue.patrol.rotation.waiting": "between rounds",
		"queue.patrol.rotation.model": "Model",
		"queue.patrol.rotation.agent": "Agent",
		"queue.patrol.count.rounds": "{n} rounds",
		"queue.patrol.count.records": "{n} records",
		"queue.patrol.running": "patrol running",
		"queue.patrol.yielding": "patrol giving way",
		"queue.patrol.waiting": "patrol between rounds",
		"queue.patrol.waitingUntil": "patrol next round {time}",
		"queue.patrol.stopped": "patrol stopped",
		"queue.patrol.unknown": "patrol state unknown",
		"queue.patrolState.running": "running",
		"queue.patrolState.yielding": "giving way",
		"queue.patrolState.waiting": "waiting",
		"queue.patrolState.waitingUntil": "next round {time}",
		"queue.patrolState.stopped": "stopped",
		"queue.patrolState.unknown": "state unknown",
		"queue.duration.minutes": "{m}m",
		"queue.duration.hours": "{h}h {m}m",
		"queue.ago.now": "just now",
		"queue.ago.minutes": "{m}m ago",
		"queue.ago.hours": "{h}h ago",
		"queue.ago.days": "{d}d ago",
		"queue.wait.lockAt": "waiting for the {agent} lock · #{n}",
		"queue.state.cancelling": "cancelling",
		"queue.attempt": "attempt {n}",
		"queue.slotCount": "slot {used}/{max}",
		"queue.tag.running": "running",
		"queue.tag.runningSlot": "running #{slot}",
		"queue.tag.starting": "starting",
		"queue.tag.cancelling": "cancelling",
		"queue.tag.queued": "queued",
		"queue.tag.queuedAt": "queued #{n}",
		"queue.tag.slot": "slot wait",
		"queue.tag.memory": "memory wait",
		"queue.tag.quota": "quota wait",
		"queue.tag.retry": "retry wait",
		"queue.tag.later": "waiting to resume",
		"queue.fact.wakes": "resumes {time}",
		"queue.fact.startedAt": "started {time}",
		"queue.fact.queuedAt": "queued since {time}",
		"queue.chip.waiting": "waiting {time}",
		"queue.fallback": "fallback",
		"queue.patrolTag": "patrol",
		"queue.noRunnerApi": "No RUNNER_API 2: not in the queue order; its order and model cannot change",
		"queue.holderOther": "The lock is held by {id}",
		"queue.holderUnnamed": "The lock is held, but no holder is registered (one taking it right now, or a task the current runner did not start)",
		"queue.quotaHint": "Quota is out until {time} ({by} hit it); the others wait for it",
		"queue.ops.missing": "The ops entry is unavailable, actions are off: {error}",
		"queue.ops.skew": "The ops entry differs from the repository (host {host} / repo {repo}): run ops/host/install_task_queue_ops.sh",
		"queue.ops.version": "ops {v}",
		"queue.ops.footer": "ops {v} · runner api {runner}",
		"queue.ch.weixin": "WeChat",
		"queue.ch.telegram": "Telegram",
		"queue.notify.sent": "{ch} delivered",
		"queue.notify.failed": "{ch} failed",
		"queue.notify.planned": "{ch} on finish",
		"queue.d.place": "Queue",
		"queue.d.placeValue": "#{n} in the {agent} queue",
		"queue.d.protected": "past the fair wait, cannot be overtaken",
		"queue.d.priorityValue": "priority {n}",
		"queue.d.queued": "Queued",
		"queue.d.notify": "Notify",
		"queue.d.notifyNone": "none",
		"queue.d.runner": "Runner",
		"queue.d.session": "Session",
		"queue.d.fallbackFrom": "asked for {model}, switched",
		"queue.d.effortDefault": "default",
		"queue.a.top": "To top",
		"queue.a.up": "Move up",
		"queue.a.upOf": "Move {name} up",
		"queue.a.down": "Move down",
		"queue.a.model": "Model",
		"queue.a.wrapup": "Wrap up",
		"queue.a.wrapupTitle": "Queue a wrap-up instruction: after the current step, land what is done and report STATUS",
		"queue.a.cancel": "Cancel",
		"queue.a.cancelConfirm": "Confirm cancel",
		"queue.a.retry": "Retry",
		"queue.a.log": "Log",
		"queue.a.save": "Save",
		"queue.a.close": "Close",
		"queue.a.modelHint": "Applies to the next attempt; the step running now keeps its model.",
		"queue.a.cancelQueued": "It has not started: cancelling costs nothing. Tap again to confirm.",
		"queue.a.cancelSleeping": "It waits for quota or a retry: it will not resume; the session stays resumable. Tap again to confirm.",
		"queue.a.cancelRunning": "It is running: this step's progress is lost; session {session} can be resumed. Tap again to confirm.",
		"queue.a.dismissConfirm": "Keep unchanged",
		"queue.a.reading": "Loading…",
		"queue.a.readFailed": "Read failed: {message}",
		"queue.r.failed": "Did not work: {message}",
		"queue.r.cancelledQueued": "Cancelled (had not started, nothing lost)",
		"queue.r.cancelledRunning": "Stopped, this step's progress is lost; resume: {resume}",
		"queue.r.cancelledNoSession": "Stopped (no session yet)",
		"queue.r.priority": "Now #{n} of {total}",
		"queue.r.model": "Next attempt: {model} · {effort}",
		"queue.r.retry": "Continuing as a new task: {id}",
		"queue.r.wrapup": "Wrap-up queued: delivered when the current step ends",
		"queue.back": "Back to quota and queue",
		"queue.d.open": "Show task details",
		"queue.d.live": "Live",
		"queue.d.ended": "Ended",
		"queue.d.agent": "Agent",
		"queue.d.model": "Model",
		"queue.d.started": "Started",
		"queue.d.elapsed": "Running for",
		"queue.d.took": "Took",
		"queue.d.endedAt": "Finished",
		"queue.d.resumes": "Wakes at",
		"queue.d.attempts": "Attempts",
		"queue.d.stalls": "Stalled",
		"queue.d.stallsValue": "{n} (silent with no progress, retried automatically)",
		"queue.d.latest": "Latest event",
		"queue.d.id": "Task ID",
		"queue.d.summary": "Closing report",
		"queue.d.noSummary": "No closing report was left",
		"panel.title": "Quota · queue",
		"panel.aria": "Each provider's quota and the dispatch queue",
		"panel.back": "Back to the sidebar",
		"panel.refresh": "Refresh quotas and the queue",
		"panel.activeHeading": "Active",
		"panel.quotaHeading": "Quotas",
		"panel.digest.idle": "idle",
		"panel.digest.allClear": "quotas ok",
		"panel.digest.patrolFailStreak": "patrol {n} fails in a row",
		"panel.digest.opsProblem": "ops issue",
		"panel.patrol.rhythm": "last {n}: {summary}",
		"panel.patrol.streak": "{state} ×{n}",
		"panel.patrol.streakLatest": "latest {time}",
		"panel.patrol.streakSpan": "latest {latest} (since {oldest})",
		"panel.patrol.streakAvg": "avg {time}",
		"panel.plan.anthropic": "Anthropic subscription",
		"panel.plan.chatgpt": "ChatGPT subscription",
		"panel.plan.freePool": "No provider · free pool",
		"panel.plan.gemini": "Gemini subscription",
		"balance.staleMinutes": "Refresh failed; showing the reading from {minutes} min ago",
		"panel.plan.deepseek": "This host's API account",
		"panel.plan.minimax": "Token Plan · key from the OpenClaw config",
		"panel.pool": "pool {current} → next {next}",
		"panel.poolOrder": " (file order)",
		"panel.poolSize": "{n} in pool",
		"panel.poolSwap": "{n} free models, each a stand-in for the next",
		"panel.poolUnread": "pool file not read (needs the newer host half, after a dsh restart)",
		"queue.verdict.done": "done",
		"queue.verdict.partial": "partial",
		"queue.verdict.blocked": "blocked",
		"queue.verdict.failed": "failed",
		"queue.verdict.timeout": "timed out",
		"queue.verdict.cancelled": "cancelled",
		"queue.verdict.quota": "quota stop",
		"queue.verdict.noReport": "no report",
		"queue.verdict.notStarted": "not started",
		"queue.verdict.unknown": "unknown",
		"queue.fallbackMark": "fallback",
		"queue.fallbackTitle": "fallback: {requested} was requested",
		"queue.chip.free": "free",
		"queue.notify.unknown": "{ch}: no receipt",
		"queue.receiptLegend": "From the receipt the runner writes to result.env (openclaw send succeeded / failed); no receipt = unknown, never taken as delivered",
		"panel.q.idle": "idle",
		"panel.q.run": "{n} running",
		"panel.q.queued": "{n} queued",
		"panel.q.quota": "{n} on quota",
		"panel.q.wait": "{n} waiting",
		"panel.free": "free",
		"panel.staleAt": "Refresh failed ({message}); showing the reading of {time}",
		"panel.openGroup": "Open {name}'s quota and queue",
		"panel.railTitle": "Quota · queue: {summary}",
		"panel.warn": "a window is at its threshold or a task sleeps on quota",
		"panel.queueLoading": "Reading the dispatch queue…",
		"panel.queueUnavailable": "This host has no dispatch queue; quotas are still available.",
		"panel.noSources": "No quota or dispatch source is available.",
		"queue.wait.quotaBoth": "until {time} (window {reset} + {pad}m margin)",
		"queue.wait.quotaNoWindow": "until {time} (window reset not read)",
		"queue.d.cost": "Cost",
		"queue.d.costFree": "free (opencode free pool)",
		"queue.d.costUnpriced": "— (no price for this model, not estimated)",
		"queue.d.costLive": "as of the last finished attempt",
		"queue.d.tokens": "Tokens",
		"queue.d.deadline": "Deadline",
		"queue.a.confirmLabel": "Confirm {label}",
		"queue.a.brief": "Brief",
		"queue.a.briefTitle": "Open prompt.md in the file preview (read-only)",
		"queue.a.deadline": "Deadline +2h",
		"queue.a.attempts": "Retry +1",
		"queue.a.resumes": "Resume +1",
		"queue.a.deadlineShort": "+2h",
		"queue.a.attemptsShort": "+1",
		"queue.a.resumesShort": "+1",
		"queue.a.deadlineConfirm": "Two more hours: the task holds its place in the queue longer (ceiling: dispatch + 72h). {when} Tap again to confirm.",
		"queue.a.attemptsConfirm": "One more retry after a failure or stall: another failure runs one more round. {when} Tap again to confirm.",
		"queue.a.resumesConfirm": "One more quota resume: each replays the session's context, which costs cache reads. {when} Tap again to confirm.",
		"queue.a.whenNow": "It is queued or waiting: applies within seconds.",
		"queue.a.whenNext": "It is running: this attempt keeps its time cap; applies from the next attempt.",
		"queue.a.budgetOld": "This task's runner is api {api}: its deadline and retry budgets were fixed at start, a change would not apply (tasks from api 3 on accept it).",
		"queue.timeline.heading": "Progress timeline",
		"queue.timeline.source": "Sorted by recorded time. Older tasks may have missing events.",
		"queue.timeline.older": "The queue ops entry needs updating before it can supply a timeline.",
		"queue.timeline.missing": "Run log missing; only available records are shown.",
		"queue.timeline.cut": "History omitted: {bytes} log bytes, {count} events; audit records may also be truncated. Open the full log and task directory for complete records.",
		"queue.timeline.empty": "No timestamped events recorded.",
		"queue.timeline.created": "Dispatched",
		"queue.timeline.started": "Started",
		"queue.timeline.ended": "Ended",
		"queue.timeline.lock_wait": "Waiting for lock",
		"queue.timeline.lock_acquired": "Lock acquired",
		"queue.timeline.slot_wait": "Waiting for slot",
		"queue.timeline.slot_acquired": "Slot acquired",
		"queue.timeline.memory_wait": "Waiting for host resources",
		"queue.timeline.queue": "Queue order",
		"queue.timeline.attempt": "Attempt started",
		"queue.timeline.attempt_end": "Attempt ended",
		"queue.timeline.quota": "Waiting for quota",
		"queue.timeline.retry_wait": "Waiting for retry",
		"queue.timeline.stall": "Watchdog detected a stall",
		"queue.timeline.append_submitted": "Append submitted",
		"queue.timeline.append_delivered": "Append delivered",
		"queue.timeline.append_resume": "Resuming with append",
		"queue.timeline.append_dropped": "Append not delivered",
		"queue.timeline.change": "Settings changed",
		"queue.timeline.notification": "Latest notification receipt",
		"queue.brief.heading": "Brief and appends",
		"queue.brief.prompt": "Brief prompt.md · {kb} KB",
		"queue.brief.append": "Append #{number} · {stamp}",
		"queue.brief.delivered": "delivered",
		"queue.brief.pending": "pending",
		"queue.brief.undelivered": "not delivered (the task ended first)",
		"queue.brief.big": "{kb} KB (the preview shows the whole file; the ops read is capped at 64 KB)",
		"queue.brief.noSession": "This page has no conversation, so the file preview is unavailable; the content is shown inline here. File: {path}",
		"queue.brief.noService": "This dsh has no file preview; the content is shown inline here. File: {path}",
		"queue.brief.noDir": "The plugin's host half is older and does not say where task directories are: the brief opens after a dsh restart.",
		"queue.brief.failed": "The preview did not open: {message}. File: {path}",
		"queue.brief.opened": "Opened {file} in the preview",
		"queue.brief.appendFull": "Show full text",
		"queue.brief.openFull": "Open full file",
		"queue.brief.appendTruncated": "Inline text is capped; use the link for the full file.",
		"queue.d.sec.run": "Run settings",
		"queue.d.sec.allowance": "Allowance",
		"queue.d.sec.time": "Time",
		"queue.d.sec.usage": "Usage",
		"queue.d.sec.end": "End the task",
		"queue.d.sec.again": "Run again",
		"queue.d.sec.raw": "Raw record",
		"queue.d.region": "Details of {name}",
		"queue.a.viewGroup": "View (read-only)",
		"queue.a.confirm": "Confirm",
		"queue.d.notRecorded": "not recorded",
		"queue.d.retries": "Retries",
		"queue.d.quotaResumes": "Resumes",
		"queue.d.usedOf": "{used} of {max} used",
		"queue.d.slotOf": "slot {slot} of {max}",
		"queue.d.slotValue": "slot {slot}",
		"queue.d.source": "Paid by",
		"queue.d.windows": "Windows",
		"queue.d.pool": "Free pool",
		"queue.d.quotaOut": "Out of quota",
		"queue.d.costFreeShort": "free",
		"queue.d.costEstimate": "estimated at API prices, not billed",
		"queue.d.tokensTotal": "{total} total",
		"queue.d.tokensSplit": "in {in} · cache write {w} · cache read {r} · out {out}",
		"queue.brief.needsHost": "The appends list needs the updated host half (a dsh restart); the brief itself opens now.",
		"queue.brief.none": "No appends",
		"queue.brief.readOnly": "Read-only: change it with dispatch.sh append (--queue while it runs)",
		"queue.r.needsHost": "The plugin's host half on this host is older: this action works after a dsh restart.",
		"stats.command": "Task and token totals (last 7 days; patrol excluded)",
		"stats.title": "Dispatch stats",
		"stats.cardTitle": "Stats",
		"stats.window.days": "last {n} days",
		"stats.window.since": "since {date}",
		"stats.window.all": "all time",
		"stats.window.patrol": "{window} (incl. patrol)",
		"stats.tasks": "{n} tasks",
		"stats.tokens": "{tokens} tokens",
		"stats.costEstimate": "API {cost}",
		"stats.free": "free",
		"stats.costUnpricedCount": "+{n} unpriced",
		"stats.costNoRunCount": "{n} no-run",
		"stats.costUsdNote": "≈ {cost} · priced in USD (API list-price estimate, not billed)",
		"stats.costZero": "{cost} · known zero: the task has a token/cost record with COST_USD=0.00 (not missing data)",
		"stats.metric.tasks": "Tasks",
		"stats.metric.tokens": "Tokens",
		"stats.metric.cost": "API estimate",
		"stats.card.done": "{done}/{settled} done",
		"stats.card.live": "{n} live",
		"stats.partial": "{n} partial",
		"stats.unfinished": "{n} unfinished",
		"stats.live": "{n} live",
		"stats.open": "Open stats",
		"stats.back": "Back to the queue",
		"stats.cardAria": "{title} · {window} · {tasks} · {tokens} · API {cost} · {done}/{settled} done · {partial} partial · {unfinished} unfinished · {open}",
		"stats.reading": "Reading stats…",
		"stats.retry": "Retry",
		"stats.tokenHeading": "Token / API estimate",
		"stats.doneHeading": "Completion",
		"stats.agentsHeading": "By agent",
		"stats.agentsSub": "Token / API estimate · completion",
		"stats.chart.title": "Daily tokens · by provider",
		"stats.chart.sub": "Stacked provider bars · height = daily total",
		"stats.chart.zero": "{n} days had no task; drawn as 0, not missing",
		"stats.chart.unknown": "{n} tasks had no token record; the bars are lower bounds",
		"stats.chart.unknownShort": "{n} unrecorded",
		"stats.chart.aria": "Daily tokens: {days}; total {total}{unknown}. The bars stack providers; each bar height is the daily total.",
		"stats.legend.done": "Done",
		"stats.legend.partial": "Partial",
		"stats.legend.unfinished": "Unfinished",
		"stats.legend.live": "Live",
		"stats.table.agent": "Agent",
		"stats.table.settled": "Ended",
		"stats.table.done": "Done",
		"stats.table.doneSettled": "Done/ended",
		"stats.table.partial": "Partial",
		"stats.table.unfinished": "Unfinished",
		"stats.table.tokens": "token · API estimate",
		"stats.title.count": "{n} tasks",
		"stats.title.countLive": "{n} tasks ({live} live)",
		"stats.table.total": "Total",
		"stats.empty": "No task ended in this window.",
		"stats.unavailable": "Stats read failed: {message}",
		"stats.headline.failed": "{window} · read failed",
		"stats.note.cost": "API estimate, not subscription quota",
		"stats.usage": "Usage: /dispatch-stats [7d|30d|all|YYYY-MM-DD] [patrol] [plain] (default: last 7 days, patrol excluded; plain falls back to bars)",
		"stats.costTitle": "Estimated from the tokens frozen at each task end at API list prices; not subscription quota spent"
	}
};
/**
* Bind a dictionary to a lookup shaped exactly like the host's `t` seat, with
* `{name}` interpolation. The host supplies the real one through the slot
* registration (`locale: LOCALE_NS`); this factory exists so a render can be
* exercised without a locale service — the same seam the tests use.
*/
function createTranslator(dict) {
	return (key, params) => {
		const template = dict[key];
		if (template === void 0) return key;
		if (params === void 0) return template;
		return template.replace(/\{(\w+)\}/g, (whole, name) => Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : whole);
	};
}
/**
* Window length in minutes → the label in the active locale, host string as
* fallback. The structured fields are typed `| null` but read `== null`: a
* host that predates them omits the key entirely, so the value that actually
* arrives is `undefined`. Checking only for null rendered `NaN m` against a
* previous-version host — the exact half-deployed case this fallback exists
* for, caught by the projection test rather than in the browser.
*/
function windowLabelOf(t, window) {
	const mins = window.durationMins;
	if (mins == null || mins <= 0) return window.label;
	if (mins === 10080) return t("balance.window.week");
	if (mins % 1440 === 0) return t("balance.window.days", { n: mins / 1440 });
	if (mins % 60 === 0) return t("balance.window.hours", { n: mins / 60 });
	return t("balance.window.minutes", { n: Math.round(mins) });
}
/**
* The reset instant split into the part that always stays (date) and the
* weekday/time detail the narrow provider row hides. One formatter serves
* both {@link resetStampOf} and the row, so the two cannot drift.
*/
function resetStampPartsOf(t, window, now) {
	const ms = window.resetAtMs;
	if (ms == null) return {
		date: window.resetAt,
		detail: ""
	};
	const at = new Date(ms);
	const time = String(at.getHours()).padStart(2, "0") + ":" + String(at.getMinutes()).padStart(2, "0");
	const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
	const days = Math.round((startOfDay(at) - startOfDay(new Date(now))) / 864e5);
	if (days === 0) return {
		date: t("balance.reset.todayOnly"),
		detail: time
	};
	if (days === 1) return {
		date: t("balance.reset.tomorrowOnly"),
		detail: time
	};
	return {
		date: t("balance.reset.dateOnly", { date: at.getMonth() + 1 + "/" + at.getDate() }),
		detail: t("time.weekday." + at.getDay()) + " " + time
	};
}
/** The reset instant → the stamp in the active locale, host string as fallback. */
function resetStampOf(t, window, now) {
	const parts = resetStampPartsOf(t, window, now);
	return parts.detail === "" ? parts.date : parts.date + " " + parts.detail;
}
/** Every window of a snapshot, named and stamped for the active locale. */
function windowsOf(t, result, now) {
	return (result.snapshot?.windows ?? []).map((w) => ({
		label: windowLabelOf(t, w),
		percent: w.percent,
		reset: resetStampOf(t, w, now)
	}));
}
// src/providers.ts
/**
* Rows in the order the panel lists them (kcn, 2026-09-27): the paid,
* exclusive allowances first — the two subscriptions, then the balance and
* the token plan — and the free pool last. opencode sits low not because it
* is weaker but because it is free and interchangeable: its models replace
* one another inside the pool, so it is one line for the whole pool, never a
* line per model.
*/
const PROVIDER_JOIN = [
	{
		provider: "claude",
		agent: "claude",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.anthropic"
	},
	{
		provider: "codex",
		agent: "codex",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.chatgpt"
	},
	{
		provider: "deepseek",
		agent: "dsh",
		kind: "money",
		tier: "paid",
		plan: "panel.plan.deepseek"
	},
	{
		provider: "minimax",
		agent: "mcode",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.minimax"
	},
	{
		provider: "agy",
		agent: "agy",
		kind: "windows",
		tier: "paid",
		plan: "panel.plan.gemini"
	},
	{
		provider: null,
		agent: "opencode",
		kind: "pool",
		tier: "free",
		plan: "panel.plan.freePool"
	}
];
/**
* A source's place: its row's index, times two. A provider or agent without a
* row costs an unknown amount, so it is treated as scarce: after the known
* paid rows, before the free ones (the odd slot between them).
*/
function sourceRank(key) {
	const at = PROVIDER_JOIN.findIndex((join) => key.provider != null && join.provider === key.provider || key.agent != null && join.agent === key.agent);
	if (at >= 0) return at * 2;
	const free = PROVIDER_JOIN.findIndex((join) => join.tier === "free");
	return (free < 0 ? PROVIDER_JOIN.length : free) * 2 - 1;
}
/** Items that belong to an agent (tasks, slot lanes) in the panel's order; stable, so newest-first stays newest-first within an agent. */
function byAgentRank(items) {
	return items.map((item, at) => ({
		item,
		at,
		rank: sourceRank({ agent: item.agent })
	})).sort((a, b) => a.rank - b.rank || a.at - b.at).map(({ item }) => item);
}
function invalidMoneyBalance(snapshot) {
	return snapshot.unit !== "pct" && (snapshot.isAvailable && balanceAmount(snapshot.totalBalance) === null || [
		snapshot.totalBalance,
		snapshot.grantedBalance,
		snapshot.toppedUpBalance
	].some((amount) => amount !== "" && balanceAmount(amount) === null));
}
/**
* Display projection of ONE provider's answer (test seam, like _displayEntry):
* the chip and panel render only these fields, so the view never keeps
* a second copy of the tone rules — the host already decided status and low.
* The title is the whole hover story: split, quota windows, and — when the
* refresh failed — the reason and the time of the reading still shown
* (`staleNote`). Quota rows ('pct' unit) read as USED percent (kcn: 「已使用」
* 比「剩余」直观), not money, and carry the second window ('周'/'本周') as a
* muted pill suffix — both limits visible at the header without opening the
* panel. An exhausted window gets no caption at all (kcn 反馈: 文案只会重复):
* the reading itself says 100% and `reset` carries when it frees up.
*/
function _rowDisplay(result, t, now = Date.now(), relativeAge = false) {
	if (result === null) return {
		tone: "none",
		value: "—",
		sub: null,
		reset: null,
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: t("balance.loading")
	};
	if (!result.configured) return {
		tone: "none",
		value: t("balance.unconfigured"),
		sub: null,
		reset: null,
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: result.message !== null ? cleanBalanceMessage(result.message) : t("balance.unconfiguredKey")
	};
	if (result.snapshot === null) return {
		tone: "none",
		value: "—",
		sub: null,
		reset: null,
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: result.message !== null ? cleanBalanceMessage(result.message) : t("balance.fetchFailed")
	};
	const snapshot = result.snapshot;
	const isPct = snapshot.unit === "pct";
	const symbol = isPct ? "" : snapshot.currency === "USD" ? "$" : snapshot.currency === "CNY" ? "¥" : "";
	const pctWins = isPct && Array.isArray(snapshot.windows) ? snapshot.windows.filter((w) => Number.isFinite(w.percent)) : [];
	const parsed = balanceAmount(snapshot.totalBalance) ?? NaN;
	const value = isFinite(parsed) ? isPct ? String(Math.round(parsed)) + "%" : (parsed < 0 ? "−" : "") + symbol + Math.abs(parsed).toLocaleString(void 0, { maximumFractionDigits: 2 }) : pctWins.length > 0 ? String(Math.round(pctWins[0].percent)) + "%" : "—";
	const second = pctWins.length > 1 ? pctWins[1] : null;
	const wins = windowsOf(t, result, now);
	const firstReset = wins.length > 0 ? wins[0].reset : "";
	const reset = pctWins.length > 0 && firstReset !== "" ? firstReset : null;
	const secondWin = wins.length > 1 ? wins[1] : null;
	const sub = secondWin !== null && second !== null ? "· " + secondWin.label + " " + Math.round(second.percent) + "%" + (secondWin.reset !== "" ? " ↻" + secondWin.reset : "") : null;
	const tone = result.status === "stale" ? "stale" : invalidMoneyBalance(snapshot) ? "none" : result.low || !snapshot.isAvailable ? "low" : "ok";
	const quotaTail = wins.length === 0 ? [] : snapshot.note.split(" · ").slice(snapshot.windows.length).filter((note) => note !== "");
	const quotaLine = wins.length === 0 ? snapshot.note !== "" ? snapshot.note : t("balance.windowsUsed") : [...wins.filter((w) => Number.isFinite(w.percent)).map((w) => w.reset === "" ? t("balance.windowNote", {
		label: w.label,
		percent: Math.round(w.percent)
	}) : t("balance.windowNoteReset", {
		label: w.label,
		percent: Math.round(w.percent),
		reset: w.reset
	})), ...quotaTail].join(" · ");
	const parts = [
		snapshot.unit === "pct" ? quotaLine : t("balance.apiBalance"),
		!isPct && balanceAmount(snapshot.grantedBalance) !== null ? t("balance.granted") + symbol + snapshot.grantedBalance : null,
		!isPct && balanceAmount(snapshot.toppedUpBalance) !== null ? t("balance.toppedUp") + symbol + snapshot.toppedUpBalance : null,
		snapshot.isAvailable || isPct ? null : t("balance.insufficient"),
		result.status === "stale" ? staleNote(result, t, now, relativeAge) : null,
		invalidMoneyBalance(snapshot) ? t("balance.fetchFailed") : null
	].filter((part) => part !== null);
	const winViews = wins.filter((w) => Number.isFinite(w.percent)).map((w) => ({
		label: w.label,
		percent: Math.round(w.percent),
		reset: w.reset
	}));
	const tightest = winViews.reduce((max, w) => max === null || w.percent > max.percent ? w : max, null);
	const tightestPct = tightest === null ? isFinite(parsed) ? Math.round(parsed) : null : tightest.percent;
	return {
		tone,
		value,
		sub,
		reset,
		level: isPct ? _usedLevel(tightestPct, result.threshold) : null,
		windows: winViews,
		windowsText: winViews.map((w) => `${w.label} ${w.percent}%`).join(" · "),
		resets: [...new Set(winViews.map((w) => w.reset).filter((r) => r !== ""))],
		title: parts.join(" · ")
	};
}
/**
* Strip host filesystem paths wrapped in parentheses from user-facing balance
* errors (e.g. `(/root/.claude/.credentials.json)`) so neither chat replies nor
* browser tooltips leak machine paths while keeping the actual cause intact.
*/
function cleanBalanceMessage(message) {
	let out = "";
	let i = 0;
	while (i < message.length) {
		const ch = message[i];
		if (ch === "(" || ch === "（") {
			const close = ch === "(" ? ")" : "）";
			const end = message.indexOf(close, i + 1);
			if (end > i + 1) {
				const inner = message.slice(i + 1, end).trim();
				if (!/[\s]/.test(inner) && (inner.startsWith("~/") && inner.length > 2 || inner.startsWith("/") && inner.indexOf("/", 1) > 1)) {
					out = out.trimEnd();
					i = end + 1;
					continue;
				}
			}
		}
		out += ch;
		i += 1;
	}
	return out.replace(/ {2,}/g, " ").trim();
}
/**
* What a provider row says when its refresh failed: the reason, and when the
* reading it still shows was taken. Without the time, a five-hour-old balance
* and a one-minute-old one read the same on the folded row, next to a quota
* window's own reset clock (#3119). One sentence for the folded row, its hover
* title and the open panel, so the three cannot disagree.
*/
function staleNote(result, t, now, relativeAge) {
	const message = result.message !== null ? cleanBalanceMessage(result.message) : null;
	const asOf = result.snapshot?.asOf ? Date.parse(result.snapshot.asOf) : NaN;
	if (Number.isFinite(asOf)) {
		if (relativeAge) return t("balance.staleMinutes", { minutes: Math.max(1, Math.round((now - asOf) / 6e4)) });
		const time = resetStampOf(t, {
			resetAt: "",
			resetAtMs: asOf
		}, now);
		return message !== null && message !== "" ? t("panel.staleAt", {
			message,
			time
		}) : t("balance.staleAt", { time });
	}
	return message !== null && message !== "" ? t("balance.staleWith", { message }) : t("balance.stale");
}
/**
* The one line a panel row says out loud when something is wrong — stale
* reason, unconfigured key, insufficient money balance. A healthy number
* earns no caption at all; null means silence. An exhausted quota window
* is silence too (kcn 反馈): its 100% bar and reset stamp in the per-window
* rows are the message; a caption would only replace them.
*/
function _balanceNote(result, t, now = Date.now(), relativeAge = false) {
	if (result === null) return null;
	if (!result.configured) return result.message !== null ? cleanBalanceMessage(result.message) : t("balance.unconfiguredKey");
	if (result.snapshot === null) return result.message !== null ? cleanBalanceMessage(result.message) : t("balance.fetchFailed");
	if (result.status === "stale") return staleNote(result, t, now, relativeAge);
	if (invalidMoneyBalance(result.snapshot)) return t("balance.fetchFailed");
	if (!result.snapshot.isAvailable) return result.snapshot.unit === "pct" ? null : t("balance.insufficient");
	if (result.low) {
		if (result.snapshot.unit === "pct") return (result.snapshot.windows ?? []).length > 0 ? null : t("balance.windowAt", { percent: 100 - result.threshold });
		return t("balance.lowMoney", { amount: (result.snapshot.currency === "USD" ? "$" : result.snapshot.currency === "CNY" ? "¥" : "") + result.threshold });
	}
	return null;
}
/** A live task queued for something another task of its agent holds (the backlog patrol yields to). */
const queuedFor = (task) => task.waiting === "lock" || task.waiting === "slot";
/**
* Which run slot a live task holds: `SLOT=<agent>-<n>` (slots are per agent).
* Anything else is shown verbatim under the task's own agent. (The shared
* `slot-1..2` of the runners from before 2026-09-25, a bare number, had a
* bucket of its own until 2026-09-27, when none was left.)
*/
function _slotOf(task) {
	if (task.slot === "") return null;
	const lane = /^([a-z][a-z0-9]*)-(\d+)$/.exec(task.slot);
	return lane ? {
		agent: lane[1],
		slot: lane[2]
	} : {
		agent: task.agent,
		slot: task.slot
	};
}
/**
* Each agent's run slots, in the panel's order (providers.ts), limits.env's
* agents and any agent seen holding one that limits.env does not name. A full lane with a task of that agent queued
* is amber: that is the queue's reason at a glance. A host older than
* slotLimits sends none: the lanes then come from the held slots alone,
* without a maximum.
*/
function _slotLanes(result) {
	const held = result.active.map(_slotOf).filter((slot) => slot !== null);
	const limits = new Map((result.slotLimits ?? []).map((limit) => [limit.agent, limit.max]));
	for (const slot of held) if (!limits.has(slot.agent)) limits.set(slot.agent, -1);
	return byAgentRank([...limits].map(([agent, limit]) => ({
		agent,
		limit
	}))).map(({ agent, limit }) => {
		const used = held.filter((slot) => slot.agent === agent).length;
		const max = limit >= 0 ? limit : null;
		const queued = result.active.some((task) => task.agent === agent && queuedFor(task));
		return {
			agent,
			used,
			max,
			tone: max !== null && used >= max && queued ? "stale" : used > 0 ? "ok" : "none"
		};
	});
}
function durationOf(t, ms) {
	const mins = Math.max(0, Math.floor(ms / 6e4));
	return mins < 60 ? t("queue.duration.minutes", { m: mins }) : t("queue.duration.hours", {
		h: Math.floor(mins / 60),
		m: mins % 60
	});
}
function agoOf(t, ms) {
	const mins = Math.max(0, Math.floor(ms / 6e4));
	if (mins < 1) return t("queue.ago.now");
	if (mins < 60) return t("queue.ago.minutes", { m: mins });
	if (mins < 2880) return t("queue.ago.hours", { h: Math.floor(mins / 60) });
	return t("queue.ago.days", { d: Math.floor(mins / 1440) });
}
/**
* One live task's status phrase and its tone. One colour, one meaning:
* 'ok' (the host's business blue) = holding its agent's lock and running,
* 'stale' (the host's warn) = waiting for something (the lock, a slot,
* memory, a quota reset, a retry or a scheduled resume), 'none' = neither yet (starting).
*/
function _taskStatus(task, t, now = Date.now(), windows) {
	const stamp = (ms) => resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	const at = (key, ms) => ms === null ? t(key + "NoTime") : t(key, { time: stamp(ms) });
	if (task.cancelling) return {
		tone: "none",
		text: t("queue.state.cancelling")
	};
	switch (task.waiting) {
		case "lock": return {
			tone: "stale",
			text: task.position ? t("queue.wait.lockAt", {
				agent: task.agent,
				n: task.position
			}) : t("queue.wait.lock", { agent: task.agent })
		};
		case "slot": return {
			tone: "stale",
			text: t("queue.wait.slot", { agent: task.agent })
		};
		case "memory": return {
			tone: "stale",
			text: t("queue.wait.memory")
		};
		case "quota": {
			if (task.wakeAtMs === null || windows === void 0) return {
				tone: "stale",
				text: at("queue.wait.quota", task.wakeAtMs)
			};
			const wake = task.wakeAtMs;
			const resets = windows.map((w) => w.resetAtMs ?? null).filter((ms) => ms !== null && ms <= wake + 6e4 && wake - ms < 216e5);
			if (resets.length === 0) return {
				tone: "stale",
				text: t("queue.wait.quotaNoWindow", { time: stamp(wake) })
			};
			const reset = Math.max(...resets);
			return {
				tone: "stale",
				text: t("queue.wait.quotaBoth", {
					time: stamp(wake),
					reset: stamp(reset),
					pad: Math.max(0, Math.round((wake - reset) / 6e4))
				})
			};
		}
		case "retry": return {
			tone: "stale",
			text: at("queue.wait.retry", task.wakeAtMs)
		};
		case "later": return {
			tone: "stale",
			text: task.wakeAtMs === null ? t("queue.wait.laterNoTime") : t("queue.wait.later", { time: clockOf(task.wakeAtMs, now) })
		};
	}
	const slot = _slotOf(task);
	if (slot === null) return {
		tone: "none",
		text: t("queue.state.starting")
	};
	return {
		tone: "ok",
		text: slot.slot === "1" ? t("queue.state.running") : t("queue.state.runningSlot", { slot: slot.slot })
	};
}
/** Keep the runner's execution verdict and the model's report in separate, named slots. */
function executionText(state, t) {
	return t("queue.execution." + ({
		ok: "ok",
		partial: "ok",
		unverified: "ok",
		failed: "failed",
		cancelled: "cancelled",
		timeout: "timeout",
		blocked: "blocked",
		quota: "quota",
		queued: "queued"
	}[state] ?? "unknown"));
}
function reportText(outcome, t, executionState = "ok") {
	if (outcome === "DONE" && ![
		"ok",
		"partial",
		"unverified"
	].includes(executionState)) return t("queue.report.claimedDone");
	return t("queue.report." + ([
		"DONE",
		"PARTIAL",
		"BLOCKED"
	].includes(outcome) ? outcome : "unknown"));
}
function patrolPhraseOf(result, t, now) {
	const patrol = result.patrol;
	if (patrol.phase === "waiting" && patrol.untilMs !== null) return t("queue.patrol.waitingUntil", { time: resetStampOf(t, {
		resetAt: "",
		resetAtMs: patrol.untilMs
	}, now) });
	return t("queue.patrol." + patrol.phase);
}
/** The ops entry answered, and its installed copy is the repository's. '' when fine, else why not. */
function opsProblem(result, t) {
	const ops = result.ops;
	if (ops === void 0) return "";
	if (!ops.available) return t("queue.ops.missing", { error: ops.error });
	if (ops.repoVersion !== "" && ops.version !== ops.repoVersion) return t("queue.ops.skew", {
		host: ops.version,
		repo: ops.repoVersion
	});
	return "";
}
/** Executor names as their makers write them. */
const AGENT_LABELS = {
	claude: "Claude Code",
	codex: "Codex",
	opencode: "OpenCode",
	agy: "Antigravity",
	mcode: "MiniMax Code"
};
const _agentLabel = (agent) => AGENT_LABELS[agent] ?? agent;
/**
* The model layer, read off the model id itself (never a hand-kept model
* list), as its maker names it in full: `claude-opus-5-5` → Claude Opus 5.5 ·
* `claude-haiku-4-5-20251001` → Claude Haiku 4.5 · `gpt-6-sol` → GPT-6 Sol ·
* `opencode/nemotron-3-ultra-free` → Nemotron 3 Ultra. No letter tile in
* front (kcn, 2026-09-27: the two-letter stand-in was noise); the room goes
* to the whole name.
*/
function _modelView(id) {
	if (id === "") return {
		label: "—",
		family: ""
	};
	const bare = id.includes("/") ? id.slice(id.lastIndexOf("/") + 1) : id;
	const title = (word) => word.charAt(0).toUpperCase() + word.slice(1);
	const claude = /^claude-([a-z]+)(?:-(\d+))?(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(bare);
	if (claude) {
		const version = [claude[2], claude[3]].filter(Boolean).join(".");
		return {
			label: "Claude " + title(claude[1]) + (version ? " " + version : ""),
			family: "claude"
		};
	}
	const gpt = /^gpt-([\d.]+)(?:-([a-z]+))?$/.exec(bare);
	if (gpt) return {
		label: "GPT-" + gpt[1] + (gpt[2] ? " " + title(gpt[2]) : ""),
		family: "gpt"
	};
	if (/^[a-z]+$/.test(bare) && !id.includes("/")) return {
		label: title(bare),
		family: bare
	};
	const words = bare.replace(/-(free|contributor)(?=-|$)/g, "").split("-").filter((word) => word !== "");
	return {
		label: words.map((word) => /^[a-z]/.test(word) ? title(word) : word).join(" "),
		family: words[0] ?? bare
	};
}
/** "Opus 5.5 · high", with the model the task will run on while it waits and the one it ran on after. */
function modelLine(task, _live) {
	const requested = task.modelRequested ?? task.model;
	const ran = task.attempts > 0 && (task.modelUsed ?? "") !== "";
	const used = ran ? task.modelUsed ?? "" : "";
	return {
		model: ran ? used : requested || task.model,
		effort: (ran ? task.effortUsed : "") || task.effortRequested || "",
		fallback: ran && requested !== "" && used !== requested
	};
}
function _notifyState(task, ch, live) {
	if ((task.notifyFailed ?? []).includes(ch)) return "failed";
	if ((task.notified ?? []).includes(ch)) return "sent";
	return live ? "planned" : "unknown";
}
function notifyChannels(task) {
	return [.../* @__PURE__ */ new Set([
		...task.notify ?? [],
		...task.notified ?? [],
		...task.notifyFailed ?? []
	])];
}
/**
* An ended task's (or round's) ONE state: the runner's verdict and the
* model's report folded into the role that most needs the reader. Both axes
* stay readable: the chip's title says both, the detail layer shows both.
*/
function _endedState(state, outcome, t) {
	const title = executionText(state, t) + (outcome === "" && state !== "ok" ? "" : " · " + reportText(outcome, t, state));
	const word = state === "failed" ? "failed" : state === "timeout" ? "timeout" : state === "cancelled" ? "cancelled" : state === "queued" ? "notStarted" : state === "quota" ? "quota" : state === "blocked" || outcome === "BLOCKED" ? "blocked" : ![
		"ok",
		"partial",
		"unverified"
	].includes(state) ? "unknown" : outcome === "DONE" ? "done" : outcome === "PARTIAL" ? "partial" : "noReport";
	const role = {
		failed: "fail",
		timeout: "fail",
		cancelled: "off",
		notStarted: "off",
		quota: "partial",
		blocked: "partial",
		done: "done",
		partial: "partial",
		noReport: "unknown",
		unknown: "unknown"
	}[word];
	return {
		text: t("queue.verdict." + word),
		role,
		title
	};
}
/**
* THE row grid (2026-09-28 redesign, kcn: 「很多地方都没有对齐显示导致 chip 过多显示杂乱」).
* Every line of the open panel — a source's head, a section head, a live
* task, an ended task, a patrol round — sits on the same five tracks
* (styles.module.css `--tq-grid`), and every fact has ONE fixed cell:
*
*            lead   when       took       rest        aside
*   line 1   glyph  name ─────────────────────────   state chip | value
*   line 2          model (+ fallback mark) ───────   receipts | tries
*   line 3          when       took                    cost
*
* `when`, `took` and `aside` are fixed widths, so a time, a duration, a cost,
* a state are on one vertical line in every row that has them; a row without
* a fact leaves its cell empty, never shifts the next one in. A head
* (source/section) has a caption line in line 2 instead of facts.
*
* RESIDENT_CHIPS: a row carries at most ONE chip, its state. Everything else
* is words in a fixed cell or a mark (receipts, fallback). What has no cell
* here is not squeezed in, wrapped or ellipsised: it lives in the detail layer
* one tap away (the report axis on its own, attempts' budget, the first queue
* wait, the patrol tag, the session). ROW_KINDS says which facts each kind
* shows; FACT_CELL where each one sits; the spec checks every rendered row
* against both, and that no row has a second chip.
*/
const FACT_ORDER = [
	"model",
	"filed",
	"tries",
	"receipt",
	"when",
	"took",
	"cost"
];
const ROW_KINDS = {
	source: {
		lead: true,
		value: true,
		facts: []
	},
	head: {
		lead: true,
		value: false,
		facts: []
	},
	task: {
		lead: true,
		value: false,
		facts: [
			"model",
			"tries",
			"when",
			"took",
			"cost"
		]
	},
	ended: {
		lead: true,
		value: false,
		facts: [
			"model",
			"receipt",
			"when",
			"took",
			"cost"
		]
	},
	round: {
		lead: true,
		value: false,
		facts: [
			"filed",
			"when",
			"took"
		]
	}
};
/** A clock for a fixed cell: "19:40" today, "10/4 19:40" another day. */
function clockOf(ms, now) {
	const d = new Date(ms);
	const n = new Date(now);
	const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
	return d.toDateString() === n.toDateString() ? hm : `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}
/**
* A live task's state chip: the short word (the group head already names the
* agent), its role, and the whole phrase (_taskStatus: which lock, the wake
* and the window it waits for) as the chip's title. A wake time is the 'when'
* cell, where an ended task keeps when it ended.
*/
function _taskState(task, t, now = Date.now(), windows) {
	const status = _taskStatus(task, t, now, windows);
	const stamp = (ms) => resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	const since = task.startedAtMs ?? task.queuedAtMs;
	const when = (task.waiting === "quota" || task.waiting === "retry" || task.waiting === "later") && task.wakeAtMs !== null ? {
		text: clockOf(task.wakeAtMs, now),
		said: t("queue.fact.wakes", { time: stamp(task.wakeAtMs) }),
		voice: "warn"
	} : since != null ? {
		text: clockOf(since, now),
		said: t(_slotOf(task) === null ? "queue.fact.queuedAt" : "queue.fact.startedAt", { time: stamp(since) })
	} : null;
	const slot = _slotOf(task);
	const word = task.cancelling ? "cancelling" : task.waiting === "lock" ? task.position ? "queuedAt" : "queued" : task.waiting === "slot" ? "slot" : task.waiting === "memory" ? "memory" : task.waiting === "quota" ? "quota" : task.waiting === "retry" ? "retry" : task.waiting === "later" ? "later" : slot === null ? "starting" : slot.slot === "1" ? "running" : "runningSlot";
	const role = word === "running" || word === "runningSlot" ? "run" : word === "queued" || word === "queuedAt" || word === "slot" ? "queue" : word === "quota" ? "sleep" : word === "cancelling" ? "off" : "wait";
	return {
		chip: {
			text: t("queue.tag." + word, {
				n: task.position ?? 0,
				slot: slot?.slot ?? ""
			}),
			role,
			title: status.text
		},
		when
	};
}
/** The model cell: the full model name and effort, and the fallback mark when it ran on another model. */
function modelFact(task, live, t) {
	const m = modelLine(task, live);
	if (m.model === "") return null;
	const label = _modelView(m.model).label;
	const redundantEffort = m.effort !== "" && new RegExp("(?:^|[\\s-])" + m.effort.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$", "i").test(label);
	const text = label + (m.effort && !redundantEffort ? " · " + m.effort : "");
	const requested = task.modelRequested ?? "";
	return {
		text,
		title: m.model,
		said: text + (m.fallback ? " · " + t("queue.fallbackTitle", { requested: _modelView(requested).label }) : ""),
		mark: m.fallback ? {
			role: "fallback",
			text: t("queue.fallbackMark"),
			title: t("queue.fallbackTitle", { requested: _modelView(requested).label })
		} : null
	};
}
/** The cost cell: the API-price estimate, 'free', or '—' when the model has no price row (title says which). */
function costFact(task, t, live) {
	const cost = _costOf(task);
	if (cost === null) return null;
	const legend = t("queue.chip.cost") + (live ? " · " + t("queue.d.costLive") : "");
	return cost.kind === "unpriced" ? {
		text: "—",
		said: t("queue.chip.unpriced"),
		title: t("queue.chip.unpriced") + " · " + legend,
		voice: "quiet"
	} : {
		text: cost.kind === "free" ? t("queue.chip.free") : cost.short,
		said: legend + " " + cost.short,
		title: legend
	};
}
/** A live task as a row: state chip; model, tries; when it wakes, how long, cost so far. */
function taskRow(task, t, now, open, windows) {
	const state = _taskState(task, t, now, windows);
	const since = task.queuedAtMs ?? task.startedAtMs;
	const running = _slotOf(task) !== null;
	const tries = [task.attempts > 1 ? t("queue.attempt", { n: task.attempts }) : null, task.stalls ? t("queue.stalls", { n: task.stalls }) : null].filter((part) => part !== null);
	return {
		kind: "task",
		key: task.id,
		lead: {
			agent: task.agent,
			size: 12
		},
		name: task.name,
		state: state.chip,
		facts: {
			model: modelFact(task, true, t),
			tries: tries.length === 0 ? null : {
				text: tries.join(" · "),
				voice: task.stalls ? "warn" : void 0
			},
			when: state.when,
			took: since == null ? null : {
				text: durationOf(t, now - since),
				said: t(running ? "queue.chip.elapsed" : "queue.chip.waiting", { time: durationOf(t, now - since) })
			},
			cost: costFact(task, t, true)
		},
		open: () => {
			open(task.id);
		},
		attrs: {
			"data-tq-task": task.id,
			"data-tq-waiting": task.waiting
		}
	};
}
/** An ended task as a row: its one verdict; model and receipts; when, how long, what it cost. */
function endedRow(task, t, now, open) {
	const stamp = (ms) => resetStampOf(t, {
		resetAt: "",
		resetAtMs: ms
	}, now);
	return {
		kind: "ended",
		key: task.id,
		lead: {
			agent: task.agent,
			size: 12
		},
		name: task.name,
		state: _endedState(task.state, task.outcome, t),
		facts: {
			model: modelFact(task, false, t),
			receipt: notifyChannels(task).length === 0 ? null : {
				text: "",
				receipts: notifyChannels(task).map((ch) => ({
					ch,
					state: _notifyState(task, ch, false)
				})),
				said: notifyChannels(task).map((ch) => t("queue.notify." + _notifyState(task, ch, false), { ch: t("queue.ch." + ch) })).join(" · ")
			},
			when: task.updatedAtMs === null ? null : {
				text: agoOf(t, now - task.updatedAtMs),
				title: t("queue.d.endedAt") + " " + stamp(task.updatedAtMs)
			},
			took: task.startedAtMs === null || task.updatedAtMs === null ? null : {
				text: durationOf(t, task.updatedAtMs - task.startedAtMs),
				said: t("queue.chip.took", { time: durationOf(t, task.updatedAtMs - task.startedAtMs) })
			},
			cost: costFact(task, t, false)
		},
		open: () => {
			open(task.id);
		},
		attrs: {
			"data-tq-task": task.id,
			"data-tq-waiting": ""
		}
	};
}
/**
* What a round routed through the filing gate, from the third `/` field patrol.sh writes
* (`P1#2240 P2#2241 +2 digest +1 comment`, 2026-10-01): each issue with its severity, how many
* findings went to the digest, how many were added to an issue on the same root cause. A P0 is
* said as a warning. Null when the round filed nothing (or ran before the field existed).
*/
function roundFiled(filed, t) {
	const issues = [...filed.matchAll(/\b(P[0-3])#(\d+)/g)].map((m) => ({
		sev: m[1],
		n: m[2]
	}));
	const digest = Number(/\+(\d+) digest\b/.exec(filed)?.[1] ?? 0);
	const comment = Number(/\+(\d+) comment\b/.exec(filed)?.[1] ?? 0);
	const candidate = Number(/\+(\d+) candidate\b/.exec(filed)?.[1] ?? 0);
	const parts = [
		...issues.length > 0 ? [{ text: t("queue.round.issueCount", { n: issues.length }) }] : [],
		...issues.map(({ sev, n }) => ({
			text: `${sev} #${n}`,
			severity: sev,
			href: `https://github.com/KCNyu/clawock/issues/${n}`
		})),
		...digest > 0 ? [{ text: t("queue.round.digest", { n: String(digest) }) }] : [],
		...comment > 0 ? [{ text: t("queue.round.comment", { n: String(comment) }) }] : [],
		...candidate > 0 ? [{ text: t("queue.round.candidate", { n: String(candidate) }) }] : []
	];
	if (parts.length === 0) return null;
	return {
		text: parts.map((part) => part.text).join(" · "),
		parts,
		said: t("queue.round.filed", { what: parts.map((part) => part.text).join(", ") }),
		title: filed,
		voice: issues.some(({ sev }) => sev === "P0") ? "warn" : void 0
	};
}
/** A finished patrol round as a row (rounds.tsv: `[preempted:|yielded:]STATE[/OUTCOME[/FILED]]`). */
function roundRow(round, t, now) {
	const how = /^(preempted|yielded):/.exec(round.result)?.[1] ?? "";
	const [state = "", outcome = "", filed = ""] = round.result.slice(how === "" ? 0 : how.length + 1).split("/");
	const ended = localStampMs(round.endedAt);
	return {
		kind: "round",
		key: "round-" + round.endedAt + round.round,
		lead: { section: "patrol" },
		name: round.axis === "" ? round.round : t("queue.round.name", {
			round: round.round,
			axis: round.axis
		}),
		state: how === "preempted" ? {
			text: t("queue.round.preempted"),
			role: "partial",
			title: round.result
		} : how === "yielded" ? {
			text: t("queue.round.yielded"),
			role: "off",
			title: round.result
		} : {
			..._endedState(state, outcome, t),
			title: round.result
		},
		facts: {
			filed: roundFiled(filed, t),
			model: round.model === void 0 || round.model === "" ? null : {
				text: (round.agent === void 0 || round.agent === "" || round.model.startsWith(round.agent + "/") ? "" : round.agent + " · ") + round.model,
				title: round.task === void 0 || round.task === "" ? round.model : round.task
			},
			when: ended === null ? null : {
				text: agoOf(t, now - ended),
				title: t("queue.d.endedAt") + " " + round.endedAt
			},
			took: round.seconds === null ? null : {
				text: durationOf(t, round.seconds * 1e3),
				said: t("queue.chip.took", { time: durationOf(t, round.seconds * 1e3) })
			}
		},
		attrs: { "data-tq-round": round.round }
	};
}
/** Live tasks of one agent in the order they hold / will take its lock. */
function groupOrder(tasks, queue) {
	const rank = (task) => {
		if (task.slot !== "" || queue?.holder === task.id) return 0;
		const at = queue?.order.indexOf(task.id) ?? -1;
		return at >= 0 ? 1 + at : 1e3;
	};
	return [...tasks].sort((a, b) => rank(a) - rank(b) || (a.queuedAtMs ?? a.startedAtMs ?? 0) - (b.queuedAtMs ?? b.startedAtMs ?? 0));
}
/**
* The panel's sources in providers.ts's order (sourceRank: the paid,
* exclusive allowances first, the free pool last, anything without a row
* among the paid ones). A joined row with a dispatch agent renders with its
* queue; an agent the queue reports that no row names gets a line of its own;
* a provider without an agent renders when the balance answer has it. Agent
* rows need a dispatcher (C3 ②: without one only providers render); a
* provider row needs its provider.
*/
function _panelSources(providers, queue) {
	const dispatcher = queue !== null && queue.available;
	const agents = dispatcher ? /* @__PURE__ */ new Set([...(queue.slotLimits ?? []).map((l) => l.agent), ...queue.active.map((t) => t.agent)]) : /* @__PURE__ */ new Set();
	const byId = new Map(providers.map((row) => [row.provider, row]));
	const out = [];
	const placed = /* @__PURE__ */ new Set();
	for (const join of PROVIDER_JOIN) {
		const provider = join.provider === null ? null : byId.get(join.provider) ?? null;
		if (join.agent === null ? provider === null : provider === null && !dispatcher) continue;
		if (join.agent === "agy" && provider === null && !agents.has(join.agent)) continue;
		const key = join.provider ?? join.agent;
		out.push({
			key,
			label: provider?.label ?? _agentLabel(join.agent ?? key),
			join,
			provider,
			agent: dispatcher ? join.agent : null
		});
		placed.add(key);
	}
	if (dispatcher) for (const agent of agents) {
		if (agent === "" || placed.has(agent) || PROVIDER_JOIN.some((j) => j.agent === agent)) continue;
		out.push({
			key: agent,
			label: _agentLabel(agent),
			join: null,
			provider: null,
			agent
		});
		placed.add(agent);
	}
	for (const provider of providers) {
		if (placed.has(provider.provider)) continue;
		out.push({
			key: provider.provider,
			label: provider.label,
			join: null,
			provider,
			agent: null
		});
	}
	return out.map((source, at) => ({
		source,
		at,
		rank: sourceRank({
			provider: source.provider?.provider ?? source.join?.provider,
			agent: source.agent ?? source.join?.agent
		})
	})).sort((a, b) => a.rank - b.rank || a.at - b.at).map(({ source }) => source);
}
/** Where the free pool is: the model the latest opencode task used, and the next one in file order. */
function _poolPosition(result) {
	const pool = result?.opencodePool ?? [];
	const used = [...result?.active ?? [], ...result?.recent ?? []].filter((task) => task.agent === "opencode").find((task) => (task.modelUsed ?? "") !== "" && task.attempts > 0)?.modelUsed ?? "";
	if (pool.length === 0) return used === "" ? null : {
		current: used,
		next: "",
		fromOrder: false
	};
	const at = pool.indexOf(used);
	if (at < 0) return {
		current: pool[0],
		next: pool[1] ?? pool[0],
		fromOrder: true
	};
	return {
		current: used,
		next: pool[(at + 1) % pool.length],
		fromOrder: false
	};
}
/**
* A queue's state chip, the same on the folded line and on its group's head:
* the ONE state that most needs the reader, with its count — asleep on quota,
* then queued behind the lock or a slot, then another wait, then running. A
* wait outranks running because a queue implies its holder runs. Idle is no
* chip at all. `text` is every count (the line's aria-label and title).
*/
function _queueState(t, tasks) {
	const run = tasks.filter((task) => task.slot !== "").length;
	const queued = tasks.filter(queuedFor).length;
	const quota = tasks.filter((task) => task.waiting === "quota").length;
	const other = tasks.filter((task) => task.waiting === "retry" || task.waiting === "memory" || task.waiting === "later").length;
	const present = [
		[
			"panel.q.quota",
			quota,
			"sleep"
		],
		[
			"panel.q.queued",
			queued,
			"queue"
		],
		[
			"panel.q.wait",
			other,
			"wait"
		],
		[
			"panel.q.run",
			run,
			"run"
		]
	].filter(([, n]) => n > 0);
	const text = present.length === 0 ? t("panel.q.idle") : present.map(([key, n]) => t(key, { n })).join(" · ");
	const top = present[0];
	return {
		text,
		chip: top === void 0 ? null : {
			text: t(top[0], { n: top[1] }),
			role: top[2],
			title: text
		}
	};
}
/**
* A source's value column: the allowance headline (used % of the first
* window, or the balance) and its tone; for the free pool, "free" — where
* the rotation stands is a fact of its group. `reset` (the headline window's,
* resetStampOf) is read out in the line's label; the clocks themselves are
* drawn once, on the group's window bars.
*/
function sourceReading(source, row, queue, t) {
	if (row !== void 0) return {
		value: row.view.value,
		reset: row.view.reset === null ? null : "↻ " + row.view.reset,
		tone: row.view.tone,
		level: row.view.level,
		windows: row.view.windows,
		windowsText: row.view.windowsText,
		resets: row.view.resets,
		title: row.view.title
	};
	if (source.join?.kind === "pool") {
		const pos = _poolPosition(queue);
		const size = queue?.opencodePool?.length ?? 0;
		return {
			value: t("panel.free"),
			reset: null,
			tone: "none",
			level: null,
			windows: [],
			windowsText: "",
			resets: [],
			title: (pos === null ? t("panel.poolUnread") : t("panel.pool", {
				current: pos.current,
				next: pos.next || "—"
			}) + (pos.fromOrder ? t("panel.poolOrder") : "")) + (size > 1 ? " · " + t("panel.poolSwap", { n: size }) : "")
		};
	}
	return {
		value: "—",
		reset: null,
		tone: "none",
		level: null,
		windows: [],
		windowsText: "",
		resets: [],
		title: ""
	};
}
/** The patrol phase's role: running blue, giving way amber (a wait), between rounds off, stopped red. */
const PATROL_ROLE = {
	running: "run",
	yielding: "wait",
	waiting: "off",
	stopped: "fail",
	unknown: "unknown"
};
/** rounds.tsv's local "YYYY-MM-DD HH:MM:SS" as epoch ms, null when it is not one. */
function localStampMs(stamp) {
	const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$/.exec(stamp.trim());
	if (!m) return null;
	const y = +m[1], mo = +m[2], d = +m[3], h = +m[4], mi = +m[5], s = +(m[6] ?? 0);
	if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || s > 59) return null;
	const dt = new Date(y, mo - 1, d, h, mi, s);
	if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d || dt.getHours() !== h || dt.getMinutes() !== mi || dt.getSeconds() !== s) return null;
	return dt.getTime();
}
/**
* Why the supervisor gives way, read off its journal line. The patterns are
* the reasons the supervisor can actually write — `others_need_slot` and
* `round_blocks_someone` in ops/host/patrol.sh, `memory_pressure_reason` in
* ops/host/agent-dispatch/resource-pressure.sh — and the spec instantiates
* every one of those templates from the files themselves (#2071):
*   manual = a manual task waits for the lock or a slot the patrol would use
*            (the id is that task, shown so the reader knows whom it waits for);
*   slot   = the patrol's own admission: its agent's run slots are all taken;
*   memory = admission deferred on memory headroom, pressure or telemetry.
* `asking <round> to wrap up …: <demand>` is the grace before a preemption.
*/
function _patrolReason(detail) {
	const wrap = /^asking \S+ to wrap up within \d+s: (.*)$/.exec(detail);
	const why = wrap?.[1] ?? detail.replace(/^(?:waiting: |preempting \S+?(?: after a \d+s wrap-up grace)?: )/, "");
	const manual = /^(\S+) is (?:waiting for (?:an \S+ run slot|its agent lock|the \S+ lock)|queued behind the round's \S+ lock)/.exec(why);
	return {
		kind: manual ? "manual" : /^the \S+ run slot is busy$/.test(why) ? "slot" : /^memory telemetry unavailable/.test(why) ? "memoryUnread" : /^memory (?:headroom low|pressure):/.test(why) ? "memory" : "other",
		task: manual?.[1] ?? "",
		wrapUp: wrap !== null
	};
}
/** The supervisor's live status as the patrol head's caption: when the next round is, what it runs now, or why it gives way. */
function patrolCaption(result, t, now) {
	const patrol = result.patrol;
	const reason = _patrolReason(patrol.detail);
	const current = result.active.find((task) => task.id === patrol.round);
	const dispatched = /round (\S+) \(([^)]+)\)/.exec(patrol.detail);
	const axis = dispatched?.[2] ?? /^patrol-(.+)-\d{8}-\d{6}$/.exec(patrol.round)?.[1] ?? "";
	const out = [];
	if (patrol.phase === "waiting" && patrol.untilMs !== null) {
		out.push({ text: t("queue.patrolState.waitingUntil", { time: resetStampOf(t, {
			resetAt: "",
			resetAtMs: patrol.untilMs
		}, now) }) });
		out.push({ text: t(patrol.untilMs > now ? "queue.patrol.remaining" : "queue.patrol.due", { time: durationOf(t, Math.max(0, patrol.untilMs - now)) }) });
	}
	if (patrol.phase === "yielding" || reason.wrapUp) {
		const why = reason.kind === "manual" ? t("queue.patrol.giveWay") : reason.kind === "slot" ? t("queue.patrol.waitSlot") : reason.kind === "memory" ? t("queue.patrol.memory") : reason.kind === "memoryUnread" ? t("queue.patrol.memoryUnread") : t("queue.patrol.otherReason");
		if (reason.wrapUp) out.push({
			text: t("queue.patrol.wrapUp"),
			voice: "warn"
		});
		out.push({
			text: why,
			voice: "warn",
			title: patrol.detail
		});
		if (reason.task !== "") out.push({
			text: reason.task,
			title: t("queue.patrol.forTask", { id: reason.task })
		});
	}
	if (patrol.phase === "running" || patrol.phase === "yielding" && current !== void 0) {
		if (dispatched || axis) out.push({
			text: dispatched ? t("queue.round.name", {
				round: dispatched[1],
				axis
			}) : axis,
			title: patrol.round
		});
		if (current?.startedAtMs != null) out.push({ text: t("queue.chip.elapsed", { time: durationOf(t, now - current.startedAtMs) }) });
		if (current !== void 0 && current.waiting !== "") out.push({
			text: _taskStatus(current, t, now).text,
			voice: "warn"
		});
	}
	return out;
}
/** The cost cell: an API-price estimate, 'free', or '—' when the model is unpriced; null when nothing was recorded. */
function _costOf(task) {
	if (task.tokensTotal == null) return null;
	const cost = task.costUsd ?? "";
	if (cost === "free") return {
		short: "free",
		kind: "free"
	};
	if (/^\d+(\.\d+)?$/.test(cost)) return {
		short: "$" + cost,
		kind: "usd"
	};
	return {
		short: "—",
		kind: "unpriced"
	};
}
/**
* A source as a row: the sidebar's folded line and its group's head in the
* panel are this one view (the same glyph, name and value in the same
* columns), so the line a reader taps is the line the panel opens on. The
* folded line adds the queue's one state chip (its tasks are not on screen);
* the head adds its caption — the plan, the run slots, the pool — in words.
*/
function sourceView(source, row, result, t) {
	const reading = sourceReading(source, row, result, t);
	const queue = source.agent === null || result === null || !result.available ? null : _queueState(t, result.active.filter((task) => task.agent === source.agent));
	const lane = source.agent === null || result === null || !result.available ? void 0 : _slotLanes(result).find((l) => l.agent === source.agent);
	const snapshot = row?.result.snapshot;
	return {
		kind: "source",
		key: source.key,
		lead: { source },
		name: source.label,
		value: {
			text: reading.value,
			tone: reading.tone,
			level: reading.level,
			unit: snapshot === null || snapshot === void 0 ? void 0 : snapshot.unit === "pct" ? t("balance.used") : t("balance.balanceShort"),
			foldedUnit: snapshot?.unit === "money" ? t("balance.balanceShort") : void 0,
			windows: reading.windows,
			windowsText: reading.windowsText,
			resets: reading.resets,
			stale: reading.tone === "stale"
		},
		state: queue?.chip ?? null,
		facts: {},
		caption: [{ text: source.join?.plan === void 0 ? "" : t(source.join.plan) }, lane === void 0 ? { text: "" } : {
			text: t("queue.slotCount", {
				used: lane.used,
				max: lane.max ?? "—"
			}),
			voice: lane.tone === "stale" ? "warn" : void 0,
			title: t("queue.lanesTitle")
		}],
		reading,
		queue
	};
}
/** Provider rows with their display projection: what every surface of the cell reads. */
function balanceRows(result, t, now) {
	return (result?.providers ?? []).map((provider) => ({
		...provider,
		view: _rowDisplay(provider.result, t, now, provider.provider === "agy"),
		note: _balanceNote(provider.result, t, now, provider.provider === "agy")
	}));
}
/** The provider windows of an agent (a quota wait names the reset it waits for). */
function agentWindows(rows, agent) {
	const join = PROVIDER_JOIN.find((j) => j.agent === agent);
	return (join?.provider ? rows.get(join.provider) : void 0)?.result.snapshot?.windows;
}
function allowanceDetail(row, t, now) {
	const wins = row.result.snapshot === null ? [] : windowsOf(t, row.result, now);
	if (wins.length > 0) return {
		kind: "windows",
		windows: wins.map((w) => {
			const fill = w.percent === null ? null : Math.max(0, Math.min(100, Math.round(w.percent)));
			const state = row.view.tone === "stale" ? "stale" : fill === null ? "unknown" : _usedLevel(fill, row.result.threshold);
			return {
				label: w.label,
				percent: w.percent,
				fill,
				reset: w.reset,
				state
			};
		})
	};
	if (row.note !== null) return null;
	const title = row.view.title;
	if (title === "") return null;
	const prefix = t("balance.apiBalance") + " · ";
	return {
		kind: "text",
		text: title.startsWith(prefix) ? title.slice(prefix.length) : title
	};
}
function panelGroup(source, result, rows, t, now, open) {
	const row = source.provider === null ? void 0 : rows.get(source.provider.provider);
	const agent = source.agent;
	const tasks = agent === null || result === null ? [] : result.active.filter((task) => task.agent === agent);
	const queue = agent === null ? void 0 : (result?.queues ?? []).find((q) => q.agent === agent);
	const notes = [];
	if (queue?.held && tasks.every((task) => task.id !== queue.holder)) notes.push(queue.holder !== "" ? t("queue.holderOther", { id: queue.holder }) : t("queue.holderUnnamed"));
	if (queue?.quotaUntilMs) notes.push(t("queue.quotaHint", {
		time: resetStampOf(t, {
			resetAt: "",
			resetAtMs: queue.quotaUntilMs
		}, now),
		by: queue.quotaBy
	}));
	const balanceNote = row === void 0 ? null : row.note;
	const { reading: _reading, queue: _queue, ...view } = sourceView(source, row, result, t);
	let detail = row === void 0 ? null : allowanceDetail(row, t, now);
	if (detail === null && source.join?.kind === "pool") {
		const pool = _poolPosition(result);
		const poolSize = result?.opencodePool?.length ?? 0;
		const parts = [pool === null ? t("panel.poolUnread") : t("panel.pool", {
			current: _modelView(pool.current).label,
			next: pool.next === "" ? "—" : _modelView(pool.next).label
		}) + (pool.fromOrder ? t("panel.poolOrder") : ""), poolSize > 1 ? t("panel.poolSize", { n: poolSize }) : ""].filter((part) => part !== "");
		if (parts.length > 0) detail = {
			kind: "text",
			text: parts.join(" · ")
		};
	}
	return {
		source,
		head: {
			...view,
			state: null,
			key: "head-" + source.key,
			attrs: { "data-pp-head": source.key }
		},
		row,
		balanceNote,
		detail,
		notes,
		tasks: groupOrder(tasks, queue).map((task) => ({
			task,
			row: taskRow(task, t, now, open, agentWindows(rows, task.agent))
		}))
	};
}
/** Ended work, newest first across agents: every ended task is resident. */
function recentSection(result, t, now, open) {
	if (result === null || !result.available || result.recent.length === 0) return null;
	return {
		head: {
			kind: "head",
			key: "head-recent",
			lead: { section: "recent" },
			name: t("queue.recentHeading"),
			state: null,
			facts: {}
		},
		rows: result.recent.map((task) => endedRow(task, t, now, open))
	};
}
/** A token count as one cell-sized figure: 1.49B, 625.2M, 12.3k. */
function compactCount(n) {
	const trim = (s) => s.includes(".") ? s.replace(/\.?0+$/, "") : s;
	if (n >= 1e9) return trim((n / 1e9).toFixed(2)) + "B";
	if (n >= 1e6) return trim((n / 1e6).toFixed(1)) + "M";
	if (n >= 1e3) return trim((n / 1e3).toFixed(n >= 1e5 ? 0 : 1)) + "k";
	return String(n);
}
/** A cost in its provider's unit: two decimals, a floor rather than a fake 0.00 for a sub-cent estimate. */
function moneyText(n, unit = "$") {
	if (!(n > 0)) return unit + "0";
	return n < .01 ? "<" + unit + "0.01" : unit + n.toFixed(2);
}
function usdText(n) {
	return moneyText(n, "$");
}
/**
* The card total has to fit the 72px phone metric cell at 320px, where even
* 14px WebKit overflows a two-decimal amount by a few pixels. Keep at most five
* glyphs; the exact cents stay in the cell's title.
*/
function statsTotalText(n) {
	if (n >= 1e6) return "$" + (n / 1e6).toFixed(1) + "M";
	if (n >= 1e3) return "$" + (n / 1e3).toFixed(1) + "K";
	if (n >= 100) return "$" + String(Math.round(n));
	if (n >= 10) return "$" + n.toFixed(1);
	return usdText(n);
}
function statOf(counts, name) {
	return counts.find((count) => count.name === name)?.count ?? 0;
}
function statsTokensText(tokens, unknown) {
	return tokens > 0 || unknown === 0 ? compactCount(tokens) : "—";
}
/**
* Every API cost estimate is USD: task_queue_ops.py's estimate_usd prices tokens
* with the USD list-price table, so the figure and the `$` come from one source.
* A dsh *balance* is CNY and stays ¥; it is a different quantity from this
* estimate, never a conversion input.
*
* A known zero is printed as `$0` (a cancelled task with COST_USD=0.00 is
* not missing data); `—` is reserved for a task whose model has no price row.
*/
function statsCostSuffix(agent, t) {
	const parts = [];
	if (agent.costUnpriced > 0) parts.push(t("stats.costUnpricedCount", { n: agent.costUnpriced }));
	if ((agent.costNoRun ?? 0) > 0) parts.push(t("stats.costNoRunCount", { n: agent.costNoRun ?? 0 }));
	return parts;
}
function statsCostText(agent, t) {
	const noRun = agent.costNoRun ?? 0;
	if (agent.costUsdEstimate > 0) {
		const amount = usdText(agent.costUsdEstimate);
		const suffix = statsCostSuffix(agent, t);
		return suffix.length > 0 ? amount + " · " + suffix.join(" · ") : amount;
	}
	if (agent.costUnpriced > 0) return noRun > 0 ? "— · " + t("stats.costNoRunCount", { n: noRun }) : "—";
	if (agent.costFree > 0) return noRun > 0 ? t("stats.free") + " · " + t("stats.costNoRunCount", { n: noRun }) : t("stats.free");
	if (noRun > 0) return usdText(0) + " · " + t("stats.costNoRunCount", { n: noRun });
	return usdText(0);
}
function statsCostTitle(agent, t) {
	const noRun = agent.costNoRun ?? 0;
	if (agent.costUsdEstimate > 0) {
		const note = t("stats.costUsdNote", { cost: usdText(agent.costUsdEstimate) });
		const suffix = statsCostSuffix(agent, t);
		return suffix.length > 0 ? note + " · " + suffix.join(" · ") : note;
	}
	if (agent.costUnpriced > 0) return noRun > 0 ? t("queue.d.costUnpriced") + " · " + t("stats.costNoRunCount", { n: noRun }) : t("queue.d.costUnpriced");
	if (agent.costFree > 0) return noRun > 0 ? t("queue.d.costFree") + " · " + t("stats.costNoRunCount", { n: noRun }) : t("queue.d.costFree");
	if (noRun > 0) return t("stats.costZero", { cost: usdText(0) }) + " · " + t("stats.costNoRunCount", { n: noRun });
	return t("stats.costZero", { cost: usdText(0) });
}
const ratio = (part, whole) => whole > 0 ? Math.max(0, Math.min(1, part / whole)) : 0;
/** The host chart's categorical palette, in the design system's series order. */
const VIZ_COLORS = [
	"--tq-series-1",
	"--tq-series-2",
	"--tq-series-3",
	"--tq-series-4",
	"--tq-series-5",
	"--tq-series-6"
];
/** Stable provider → colour slots; the table order may change with volume, the colour should not. */
const VIZ_ORDER = [
	"claude",
	"codex",
	"dsh",
	"opencode",
	"minimax",
	"deepseek"
];
const vizColor = (agent, at) => VIZ_COLORS[(VIZ_ORDER.includes(agent) ? VIZ_ORDER.indexOf(agent) : at) % VIZ_COLORS.length];
/** Local calendar date `date` plus `n` days, as YYYY-MM-DD (noon avoids a DST midnight). */
function addDays(date, n) {
	const d = /* @__PURE__ */ new Date(date + "T12:00:00");
	d.setDate(d.getDate() + n);
	const pad = (x) => String(x).padStart(2, "0");
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
/**
* The daily chart's data. Every day in the rolling window is present; a day with no task has
* zero bars and a zero line, not a gap. Each day's total is the sum of that day's provider
* tokens (the same objects the bars read), so the line can never drift from the bars. Returns
* null on an old ops entry with no `daily` and for a window too wide to draw as seven bars.
*/
function statsSeries(stats, agents) {
	if (stats.daily === void 0 || stats.days === null || stats.since === null) return null;
	if (stats.days < 1 || stats.days > 7) return null;
	const providers = agents.map((agent, at) => ({
		agent: agent.agent,
		label: agent.label,
		colorVar: vizColor(agent.agent, at),
		tokens: 0,
		unknown: 0
	}));
	const days = [];
	for (let i = 0; i < stats.days; i++) {
		const date = addDays(stats.since, i);
		const row = stats.daily[date] ?? {};
		const tokens = {};
		const unknowns = {};
		let total = 0;
		let unknown = 0;
		let tasks = 0;
		for (const provider of providers) {
			const stat = row[provider.agent];
			const value = stat?.tokens ?? 0;
			const unrecorded = stat?.unknown ?? 0;
			tokens[provider.agent] = value;
			unknowns[provider.agent] = unrecorded;
			total += value;
			unknown += unrecorded;
			tasks += stat?.tasks ?? 0;
			provider.tokens += value;
			provider.unknown += unrecorded;
		}
		days.push({
			date,
			label: date.slice(5).replace("-", "/"),
			tokens,
			unknowns,
			total,
			unknown,
			tasks
		});
	}
	return {
		days,
		providers,
		maxTotal: Math.max(0, ...days.map((day) => day.total)),
		total: days.reduce((sum, day) => sum + day.total, 0),
		unknown: days.reduce((sum, day) => sum + day.unknown, 0),
		emptyDays: days.filter((day) => day.tasks === 0).length
	};
}
function statsView(stats, t) {
	if (stats == null) return null;
	const title = t("stats.title");
	const cardTitle = t("stats.cardTitle");
	const baseWindow = stats.days !== null ? t("stats.window.days", { n: stats.days }) : stats.since !== null ? t("stats.window.since", { date: stats.since }) : t("stats.window.all");
	const window = stats.patrolIncluded ? t("stats.window.patrol", { window: baseWindow }) : baseWindow;
	const zeroTotals = {
		agent: "",
		label: "",
		tasks: 0,
		settled: 0,
		done: 0,
		partial: 0,
		unfinished: 0,
		live: 0,
		tokens: 0,
		tokensUnknown: 0,
		tokensText: "0",
		costText: "—",
		costTitle: "",
		share: 0,
		doneShare: 0,
		partialShare: 0,
		unfinishedShare: 0,
		liveShare: 0,
		tokensUnknown: 0,
		costUsdEstimate: 0,
		costUnpriced: 0,
		costNoRun: 0,
		costFree: 0,
		costCellText: "—",
		costTitle: ""
	};
	if (!stats.available) return {
		title,
		cardTitle,
		window,
		headline: t("stats.headline.failed", { window }),
		summaryLine: window,
		agents: [],
		totals: zeroTotals,
		maxTokens: 0,
		series: null,
		empty: "",
		footnote: t("stats.unavailable", { message: stats.error })
	};
	const selected = byAgentRank(stats.agents.filter((agent) => agent.tasks > 0));
	if (selected.length === 0) return {
		title,
		cardTitle,
		window,
		headline: window,
		summaryLine: window,
		agents: [],
		totals: zeroTotals,
		maxTokens: 0,
		series: null,
		empty: t("stats.empty"),
		footnote: t("stats.note.cost")
	};
	const agents = selected.map((agent) => {
		const tasks = Math.max(0, agent.tasks);
		const live = Math.max(0, Math.min(agent.live, tasks));
		const settled = Math.max(0, tasks - live);
		const done = Math.max(0, Math.min(statOf(agent.outcomes, "DONE"), settled));
		const partial = Math.max(0, Math.min(statOf(agent.outcomes, "PARTIAL"), settled - done));
		const unfinished = Math.max(0, settled - done - partial);
		return {
			agent: agent.agent,
			label: _agentLabel(agent.agent),
			tasks,
			settled,
			done,
			partial,
			unfinished,
			live,
			tokens: agent.tokensTotal,
			tokensUnknown: agent.tokensUnknown,
			tokensText: statsTokensText(agent.tokensTotal, agent.tokensUnknown),
			costText: statsCostText(agent, t),
			costTitle: statsCostTitle(agent, t),
			share: 0,
			doneShare: ratio(done, settled),
			partialShare: ratio(partial, settled),
			unfinishedShare: ratio(unfinished, settled),
			liveShare: ratio(live, tasks)
		};
	});
	const maxTokens = Math.max(0, ...agents.map((agent) => agent.tokens));
	for (const agent of agents) agent.share = ratio(agent.tokens, maxTokens);
	const totals = { ...zeroTotals };
	for (const [at, agent] of agents.entries()) {
		const raw = selected[at];
		totals.tasks += agent.tasks;
		totals.settled += agent.settled;
		totals.done += agent.done;
		totals.partial += agent.partial;
		totals.unfinished += agent.unfinished;
		totals.live += agent.live;
		totals.tokens += agent.tokens;
		totals.tokensUnknown += raw.tokensUnknown;
		totals.costUsdEstimate += raw.costUsdEstimate;
		totals.costUnpriced += raw.costUnpriced;
		totals.costNoRun += raw.costNoRun ?? 0;
		totals.costFree += raw.costFree;
	}
	totals.tokensText = statsTokensText(totals.tokens, totals.tokensUnknown);
	totals.costText = statsCostText(totals, t);
	totals.costCellText = totals.costUsdEstimate > 0 ? statsTotalText(totals.costUsdEstimate) : totals.costText;
	totals.costTitle = statsCostTitle(totals, t);
	totals.doneShare = ratio(totals.done, totals.settled);
	totals.partialShare = ratio(totals.partial, totals.settled);
	totals.unfinishedShare = ratio(totals.unfinished, totals.settled);
	totals.liveShare = ratio(totals.live, totals.tasks);
	return {
		title,
		cardTitle,
		window,
		headline: [
			window,
			t("stats.tasks", { n: totals.tasks }),
			t("stats.tokens", { tokens: totals.tokensText }),
			t("stats.costEstimate", { cost: totals.costText })
		].join(" · "),
		summaryLine: [
			t("stats.tasks", { n: totals.tasks }),
			t("stats.tokens", { tokens: totals.tokensText }),
			t("stats.costEstimate", { cost: totals.costText })
		].join(" · "),
		agents,
		totals,
		maxTokens,
		series: statsSeries(stats, agents),
		empty: "",
		footnote: t("stats.note.cost")
	};
}
function progressView(progress, t, now) {
	if (progress === void 0) return null;
	const unknown = t("queue.coverage.unknown");
	const records = progress.records ?? null;
	const count = (n) => n === null ? unknown : String(n);
	const issues = (label) => "https://github.com/KCNyu/clawock/issues?q=" + encodeURIComponent("is:issue is:open label:patrol label:" + label);
	const stamp = (ms, raw) => ms === null || Number.isNaN(ms) ? raw : resetStampOf(t, {
		resetAt: raw,
		resetAtMs: ms
	}, now);
	const listed = progress.areas.filter((a) => a.open !== 0).sort((a, b) => (b.open ?? -1) - (a.open ?? -1) || a.name.localeCompare(b.name));
	const most = Math.max(0, ...listed.map((a) => a.open ?? 0));
	const openAreas = progress.areas.filter((a) => (a.open ?? 0) > 0).length;
	const openLenses = progress.lenses.filter((l) => (l.open ?? 0) > 0).length;
	const unread = progress.issuesAt === "" || [...progress.areas, ...progress.lenses].some((x) => x.open === null);
	const ended = (l) => (l.last === null ? null : localStampMs(l.last.endedAt)) ?? -1e400;
	const maxRuns = Math.max(0, ...progress.lenses.map((l) => l.rounds ?? 0));
	const conclusion = openAreas > 0 ? t("queue.coverage.openAreas", { n: openAreas }) : openLenses > 0 ? t("queue.coverage.openLenses", { n: openLenses }) : unread ? t("queue.coverage.openUnknown") : t("queue.coverage.openNone");
	return {
		title: t("queue.coverage.title"),
		conclusion,
		tone: openAreas > 0 || openLenses > 0 ? "open" : unread ? "unknown" : "none",
		alerts: [
			...records === null ? [t("queue.coverage.unreadable")] : [],
			...!progress.lensInventory || !progress.areaInventory ? [t("queue.coverage.inventoryUnreadable")] : [],
			...progress.issuesAt === "" ? [t("queue.coverage.issuesUnreadable")] : []
		],
		areaHeading: t("queue.coverage.areas"),
		areaNote: t("queue.coverage.areaNote"),
		areas: listed.map((a) => ({
			name: a.name,
			open: count(a.open),
			share: a.open === null || most === 0 ? null : a.open / most,
			hasOpen: a.open === null ? null : a.open > 0,
			href: issues("area:" + a.name)
		})),
		clear: {
			label: t("queue.coverage.clear"),
			names: progress.areas.filter((a) => a.open === 0).map((a) => ({
				name: a.name,
				href: issues("area:" + a.name)
			}))
		},
		lensHeading: t("queue.coverage.lenses"),
		lensNote: t("queue.coverage.lensNote"),
		columns: {
			last: t("queue.coverage.col.last"),
			runs: t("queue.coverage.col.runs"),
			open: t("queue.coverage.col.open")
		},
		lenses: [...progress.lenses].sort((a, b) => ended(b) - ended(a) || a.name.localeCompare(b.name)).map((l) => {
			const last = l.last === null ? null : roundRow(l.last, t, now);
			return {
				name: l.name,
				href: issues("lens:" + l.name),
				when: last?.facts.when ?? null,
				runs: count(l.rounds),
				runsShare: l.rounds === null || maxRuns === 0 ? null : l.rounds / maxRuns,
				open: count(l.open),
				hasOpen: l.open === null ? null : l.open > 0,
				last: last === null ? null : {
					round: l.last.round,
					state: last.state,
					filed: last.facts.filed ?? null,
					model: last.facts.model?.text ?? ""
				},
				none: l.rounds === null ? unknown : t("queue.coverage.notRecorded")
			};
		}),
		footnote: [...records === null ? [] : [
			t("queue.coverage.records", { n: records }),
			...progress.rejected > 0 ? [t("queue.coverage.rejected", { n: progress.rejected })] : [],
			...progress.firstAt === "" ? [] : [t("queue.coverage.since", { date: stamp(localStampMs(progress.firstAt), progress.firstAt) })]
		], ...progress.issuesAt === "" ? [] : [t("queue.coverage.issuesAt", { date: stamp(Date.parse(progress.issuesAt), progress.issuesAt) })]].join(" · "),
		empty: t("queue.coverage.inventoryUnreadable")
	};
}
/**
* The outcome strip. The list below is a chronological list; this is the same data as one thin
* shape: a segment per round, newest first like the list, colour is the round's verdict (the same
* role its chip uses). Duration is not a second height scale: one 44-minute round flattened the
* 2–10 minute rounds into a line, so the duration stays in the segment's title and the list, and
* the strip keeps the one thing a reader scans for — the run of failures.
*/
function patrolRhythm(rounds, t, now) {
	if (rounds.length < 2) return null;
	const bars = rounds.map((round) => {
		const view = roundRow(round, t, now);
		const role = view.state?.role ?? "unknown";
		const title = [
			round.round,
			round.axis,
			view.state?.text,
			view.facts.took?.text
		].filter((part) => part !== void 0 && part !== "").join(" · ");
		return {
			key: view.key,
			round: round.round,
			role,
			title
		};
	});
	const order = [
		"fail",
		"partial",
		"done",
		"off",
		"unknown"
	];
	const label = {
		fail: "queue.rhythm.failed",
		partial: "queue.rhythm.partial",
		done: "queue.rhythm.done",
		off: "queue.rhythm.yielded",
		unknown: "queue.rhythm.unknown"
	};
	const counts = /* @__PURE__ */ new Map();
	for (const bar of bars) counts.set(bar.role, (counts.get(bar.role) ?? 0) + 1);
	return {
		bars,
		summary: order.filter((role) => (counts.get(role) ?? 0) > 0).map((role) => ({
			role,
			text: t(label[role] ?? "queue.rhythm.unknown", { n: counts.get(role) ?? 0 })
		}))
	};
}
function patrolRuns(rounds, rows, t) {
	const out = [];
	let i = 0;
	while (i < rounds.length) {
		const r0 = rounds[i];
		const v0 = rows[i];
		if (!(v0.state !== null && v0.facts.filed == null)) {
			out.push({
				kind: "round",
				row: v0
			});
			i += 1;
			continue;
		}
		const sig = (round, view) => [
			view.state?.role ?? "",
			view.state?.text ?? "",
			round.axis
		].join("\0");
		const key = sig(r0, v0);
		let j = i + 1;
		while (j < rounds.length) {
			const rj = rounds[j];
			const vj = rows[j];
			if (vj.state === null || vj.facts.filed != null || sig(rj, vj) !== key) break;
			j += 1;
		}
		const count = j - i;
		if (count >= 3) {
			const slice = rounds.slice(i, j);
			const seconds = slice.map((r) => r.seconds).filter((s) => s !== null);
			const avgSec = seconds.length === slice.length && seconds.length > 0 ? seconds.reduce((sum, s) => sum + s, 0) / seconds.length : null;
			out.push({
				kind: "streak",
				state: v0.state,
				count,
				firstRound: r0.round,
				lastRound: rounds[j - 1].round,
				axis: r0.axis,
				model: v0.facts.model?.text ?? null,
				latestWhen: v0.facts.when?.text ?? "",
				oldestWhen: rows[j - 1].facts.when?.text ?? "",
				avgTook: avgSec === null ? null : durationOf(t, Math.round(avgSec) * 1e3)
			});
		} else for (let k = i; k < j; k += 1) out.push({
			kind: "round",
			row: rows[k]
		});
		i = j;
	}
	return out;
}
/**
* Patrol: a section head (the phase as its state chip, the live status as its
* caption), and one chronological history group. The raw supervisor journal
* is not a task conclusion; the head already projects its useful status.
*/
function patrolSection(result, t, now) {
	if (result === null || !result.available) return null;
	const patrol = result.patrol;
	const liveRound = result.active.find((task) => task.patrol) ?? null;
	const pool = _poolPosition(result);
	const rawRounds = patrol.rounds ?? [];
	const lastRound = rawRounds[0] ?? null;
	const roundRows = rawRounds.map((round) => roundRow(round, t, now));
	return {
		head: {
			kind: "head",
			key: "head-patrol",
			lead: { section: "patrol" },
			name: t("queue.patrolHeading"),
			state: {
				text: t("queue.patrolState." + patrol.phase),
				role: PATROL_ROLE[patrol.phase] ?? "unknown",
				title: patrolPhraseOf(result, t, now)
			},
			facts: {},
			caption: patrolCaption(result, t, now),
			attrs: { "data-tq-patrol": patrol.phase }
		},
		rounds: roundRows,
		runs: patrolRuns(rawRounds, roundRows, t),
		rhythm: patrolRhythm(rawRounds, t, now),
		progress: progressView(patrol.progress, t, now),
		rotation: {
			active: liveRound === null ? null : {
				agent: liveRound.agent,
				model: liveRound.model || liveRound.modelRequested || "",
				task: liveRound.id
			},
			pool: result.opencodePool ?? [],
			poolCurrent: pool?.current ?? "",
			poolNext: pool?.next ?? "",
			last: lastRound === null || lastRound.model === void 0 || lastRound.model === "" ? null : {
				agent: lastRound.agent ?? "",
				model: lastRound.model,
				round: lastRound.round
			}
		}
	};
}
/** The ops entry's footer: its version and runner api, or why it is missing / skewed. */
function opsFooter(result, t) {
	if (result === null || !result.available || result.ops === void 0) return null;
	const skew = opsProblem(result, t);
	const ops = result.ops;
	return {
		text: skew !== "" ? skew : t("queue.ops.footer", {
			v: ops.version,
			runner: ops.runnerApi
		}),
		bad: skew !== "",
		version: ops.available ? ops.version : "missing"
	};
}
/**
* Why a half of the cell is not (fully) there: a failed or stale queue read, a
* host without the dispatcher, a failed balance read. `error` is a transport
* failure (the fetch never answered); an in-band failure arrives in the result.
*/
function panelNotices(input, t) {
	const { queue, queueError, balances, balanceError, rowCount } = input;
	const queueProblem = queueError ?? (queue !== null && (queue.status === "stale" || queue.status === "failed") ? queue.message : null);
	const out = [];
	if (queueProblem !== null && queueProblem !== "") {
		const cold = queue === null || queue.status === "failed";
		const asOf = queue?.asOf ? Date.parse(queue.asOf) : NaN;
		const text = !cold && Number.isFinite(asOf) ? t("panel.staleAt", {
			message: queueProblem,
			time: resetStampOf(t, {
				resetAt: "",
				resetAtMs: asOf
			}, Date.now())
		}) : t(cold ? "queue.readFailed" : "queue.staleWith", { message: queueProblem });
		out.push({
			key: "qerr",
			bad: true,
			text
		});
	}
	if (queueProblem === null && queue === null) out.push({
		key: "qloading",
		bad: false,
		text: t("panel.queueLoading")
	});
	if (queueProblem === null && queue !== null && !queue.available) out.push({
		key: "qunavailable",
		bad: false,
		text: t("panel.queueUnavailable")
	});
	if (balanceError !== null) out.push({
		key: "berr",
		bad: true,
		text: rowCount === 0 ? t("balance.readFailed", { message: balanceError }) : t("balance.staleWith", { message: balanceError })
	});
	return out;
}
function panelDigest(groups, queue, patrol, footer, t) {
	const parts = [];
	let hasAlert = false;
	if (queue !== null && queue.available) parts.push(queue.active.length > 0 ? _queueState(t, queue.active).text : t("panel.digest.idle"));
	const alerts = [];
	const staleNames = [];
	for (const group of groups) {
		const row = group.row;
		if (row === void 0) continue;
		if (row.result.status === "stale") {
			staleNames.push(group.source.label);
			continue;
		}
		if (group.detail?.kind === "windows") {
			for (const w of group.detail.windows) if (w.state === "low" && w.percent !== null) alerts.push(`${group.source.label} ${w.label} ${Math.round(w.percent)}%`);
		} else if (row.view.tone === "low") alerts.push(`${group.source.label} ${row.view.value}`);
	}
	if (alerts.length > 0) {
		hasAlert = true;
		parts.push("⚠ " + alerts.join(" / "));
	}
	if (staleNames.length > 0) parts.push("☾" + t("balance.staleShort") + " " + staleNames.join("/"));
	if (patrol !== null) {
		if (patrol.head.state?.role === "fail") {
			hasAlert = true;
			parts.push("✕" + t("queue.patrol.stopped"));
		} else {
			let failStreak = 0;
			for (const round of patrol.rounds) if (round.state?.role === "fail") failStreak += 1;
			else break;
			if (failStreak >= 2) {
				hasAlert = true;
				parts.push("✕" + t("panel.digest.patrolFailStreak", { n: failStreak }));
			}
		}
	}
	if (footer?.bad) {
		hasAlert = true;
		parts.push("⚠ " + t("panel.digest.opsProblem"));
	}
	if (!hasAlert && staleNames.length === 0 && groups.length > 0) parts.push(t("panel.digest.allClear"));
	return {
		parts,
		text: parts.join(" · "),
		hasAlert
	};
}
function activeSection(groups, t) {
	const items = [];
	for (const group of groups) for (const entry of group.tasks) items.push({
		agentLabel: group.source.label,
		task: entry.task,
		row: entry.row,
		running: _slotOf(entry.task) !== null && entry.task.waiting === "",
		started: entry.task.startedAtMs ?? entry.task.queuedAtMs ?? 0
	});
	if (items.length === 0) return null;
	items.sort((a, b) => Number(b.running) - Number(a.running) || a.started - b.started);
	return {
		head: {
			kind: "head",
			key: "head-active",
			name: t("panel.activeHeading"),
			state: null,
			facts: {}
		},
		rows: items.map(({ agentLabel, task, row }) => ({
			agentLabel,
			task,
			row
		}))
	};
}
function panelModel(input, t, now, open = () => {}) {
	const rows = balanceRows(input.balances, t, now);
	const byProvider = new Map(rows.map((row) => [row.provider, row]));
	const sources = _panelSources(input.balances?.providers ?? [], input.queue);
	const groups = sources.map((source) => panelGroup(source, input.queue, byProvider, t, now, open));
	const patrol = patrolSection(input.queue, t, now);
	const footer = opsFooter(input.queue, t);
	const stats = input.queue?.available === true ? statsView(input.stats, t) : null;
	return {
		title: t("panel.title"),
		digest: panelDigest(groups, input.queue, patrol, footer, t),
		notices: panelNotices({
			...input,
			rowCount: rows.length
		}, t),
		empty: sources.length === 0 && input.balanceError === null ? input.balances === null ? t("balance.reading") : t("panel.noSources") : null,
		active: activeSection(groups, t),
		groups,
		recent: recentSection(input.queue, t, now, open),
		patrol,
		stats: stats !== null && (stats.agents.length > 0 || stats.empty === "") ? stats : null,
		footer
	};
}
// src/text.ts
/**
* The task chip's provider panel as conservative Markdown: the chat rendering of the same
* panel.ts model the sidebar draws, for a chat reply (OpenClaw `/dispatch-list`).
* It decides nothing — groups, rows, words and order all come from the model.
* Only the drawing is its own: a role is a character where the chip has
* a glyph, a window's used share is a bar of blocks where the chip has a
* hairline, and nothing relies on colour or on a monospaced font (WeChat has
* neither).
*/
/** A role's glyph as one character, in the shape the chip draws (panel.ts STATE_ROLES). */
const ROLE_MARK = {
	run: "●",
	queue: "○",
	sleep: "☾",
	wait: "⌛",
	done: "✓",
	partial: "◐",
	fail: "✕",
	off: "⊖",
	unknown: "?",
	fallback: "↩"
};
const RECEIPT_MARK = {
	sent: "✓",
	failed: "✕",
	unknown: "?",
	planned: "…"
};
const BAR_CELLS = 10;
/** A used share as a bar of blocks: ▓ used, ░ left. */
function bar(fill) {
	if (fill === null) return "░".repeat(BAR_CELLS);
	const used = Math.max(0, Math.min(BAR_CELLS, Math.round(fill / (100 / BAR_CELLS))));
	return "▓".repeat(used) + "░".repeat(BAR_CELLS - used);
}
function factText(fact, t) {
	const words = fact.receipts != null ? fact.receipts.map(({ ch, state }) => t("queue.ch." + ch) + RECEIPT_MARK[state]).join(" ") : fact.text;
	return fact.mark == null ? words : words + " " + ROLE_MARK[fact.mark.role] + fact.mark.text;
}
/**
* One row on one line, then a head's caption on the next.
*
* A list row (a task, an ended task, a round) LEADS with its state: a chat has no columns, so
* the start of the line is the only place every row shares, and what a reader scans a list for
* is the state (is anything stuck, did it fail). A head (a source, a section) leads with its
* name, then its reading and state. `warn: false` leaves the low mark off a source's reading
* when a window line below carries it (see panelText).
*/
function rowText(view, t, opts = {}) {
	const kind = ROW_KINDS[view.kind];
	const low = view.value != null && (view.value.level !== null ? view.value.level === "low" : view.value.tone === "low");
	const value = kind.value && view.value != null ? (low && opts.warn !== false ? "⚠" : "") + (view.value.unit === void 0 ? "" : view.value.unit + " ") + view.value.text : null;
	const state = view.state === null ? null : ROLE_MARK[view.state.role] + view.state.text;
	const facts = FACT_ORDER.filter((slot) => kind.facts.includes(slot) && view.facts[slot] != null).map((slot) => factText(view.facts[slot], t)).filter((text) => text !== "");
	const listed = view.kind === "task" || view.kind === "ended" || view.kind === "round";
	const line = (listed ? [state, view.name] : [
		view.name,
		value,
		state
	]).filter((part) => part !== null && part !== "").join(listed ? " · " : "  ");
	const caption = (view.caption ?? []).map((part) => part.text).filter((text) => text !== "");
	return [facts.length === 0 ? line : line + " · " + facts.join(" · "), ...caption.length === 0 ? [] : [caption.join(" · ")]];
}
const literal = (text) => text.replace(/([\\`*_[\]<>])/g, "\\$1").replace(/[\r\n]+/g, " ");
const prose = (lines) => lines.map(literal);
const CHAT_ACTIVE_FACTS = [
	"model",
	"tries",
	"when",
	"took",
	"cost"
];
const CHAT_ENDED_FACTS = [
	"model",
	"when",
	"took",
	"cost",
	"receipt"
];
function rowFacts(view, order, t) {
	const allowed = ROW_KINDS[view.kind].facts;
	return order.filter((slot) => allowed.includes(slot) && view.facts[slot] != null).map((slot) => factText(view.facts[slot], t)).filter((text) => text !== "");
}
function taskBlock(out, view, order, t, leadMeta) {
	const state = view.state === null ? null : ROLE_MARK[view.state.role] + view.state.text;
	const title = (state === null ? "" : literal(state) + " · ") + "**" + literal(view.name) + "**";
	const meta = [...leadMeta !== void 0 && leadMeta !== "" ? [leadMeta] : [], ...rowFacts(view, order, t)];
	out.push("", title);
	if (meta.length > 0) out.push("- " + literal(meta.join(" · ")));
}
function patrolRunLine(item, t) {
	if (item.kind === "round") return "- " + literal(rowText(item.row, t)[0]);
	const stateLabel = ROLE_MARK[item.state.role] + t("panel.patrol.streak", {
		state: item.state.text,
		n: item.count
	});
	const range = item.firstRound + "–" + item.lastRound;
	const whenPart = item.latestWhen === "" ? "" : item.oldestWhen !== "" && item.oldestWhen !== item.latestWhen ? t("panel.patrol.streakSpan", {
		latest: item.latestWhen,
		oldest: item.oldestWhen
	}) : t("panel.patrol.streakLatest", { time: item.latestWhen });
	const tookPart = item.avgTook === null ? "" : t("panel.patrol.streakAvg", { time: item.avgTook });
	const parts = [
		stateLabel,
		range,
		item.axis,
		whenPart,
		tookPart
	].filter((part) => part !== "");
	return "- " + literal(parts.join(" · "));
}
/**
* The message, top to bottom in the model's order. Three levels and no more:
* the title (H1) with a one-line pulse blockquote right underneath; the four
* sections (H2: active tasks when any, quotas, recently ended, patrol); inside
* each section, a bold head/title line with flat list items underneath so every
* fact keeps its own line across WeChat, Telegram and plain Markdown.
*
* A source's low mark sits on the window that is at its limit, not on the
* headline reading; stale sources carry their stale badge on the headline so
* an old reading cannot be misread as live. Consecutive zero-usage windows
* without a reset stamp share one compact line (keeping every window label and
* percentage); patrol uses the model's `runs` (collapsing >=3 identical
* non-filing rounds into a single streak line) plus its `rhythm` summary.
*/
function panelText(model, t) {
	const out = ["# " + literal(model.title)];
	if (model.digest.text !== "") out.push("> " + literal(model.digest.text));
	for (const note of model.notices) out.push((note.bad ? "⚠ " : "") + literal(note.text));
	if (model.empty !== null) out.push(literal(model.empty));
	if (model.active !== null) {
		out.push("", "## " + literal(model.active.head.name));
		for (const { agentLabel, row } of model.active.rows) taskBlock(out, row, CHAT_ACTIVE_FACTS, t, agentLabel);
	}
	if (model.groups.length > 0) out.push("", "## " + literal(t("panel.quotaHeading")));
	for (const group of model.groups) {
		out.push("");
		const windows = group.detail?.kind === "windows" ? group.detail.windows : [];
		const [head, ...caption] = rowText(group.head, t, { warn: !windows.some((w) => w.state === "low") });
		const name = group.head.name;
		const reading = "**" + literal(name) + "**" + literal(head.slice(name.length).replace(/^ +/, " "));
		const staleMark = group.head.value?.stale ? [ROLE_MARK.sleep + literal(t("balance.staleShort"))] : [];
		out.push([
			reading,
			...staleMark,
			...prose(caption)
		].join(" · "));
		if (group.balanceNote !== null) out.push("- ⚠ " + literal(group.balanceNote));
		let wi = 0;
		while (wi < windows.length) {
			const w = windows[wi];
			if (w.percent === 0 && w.reset === "" && w.state !== "low") {
				const zeroRun = [w];
				let wj = wi + 1;
				while (wj < windows.length) {
					const next = windows[wj];
					if (next.percent === 0 && next.reset === "" && next.state !== "low") {
						zeroRun.push(next);
						wj += 1;
					} else break;
				}
				out.push("- " + zeroRun.map((item) => `**${literal(item.label)}** ${t("balance.usedValue", { percent: "0%" })}`).join(" · "));
				wi = wj;
				continue;
			}
			const pct = w.percent === null ? "—" : t("balance.usedValue", { percent: Math.round(w.percent) + "%" });
			out.push(`- **${literal(w.label)}** ${bar(w.fill)} ${pct}` + (w.state === "low" ? " ⚠" : "") + (w.reset === "" ? "" : " ↻" + literal(w.reset)));
			wi += 1;
		}
		if (group.detail?.kind === "text") out.push("- " + literal(group.detail.text));
		for (const note of group.notes) out.push("- " + literal(note));
		if (model.active === null) for (const { row } of group.tasks) out.push("- " + literal(rowText(row, t)[0]));
	}
	if (model.recent !== null) {
		out.push("", "## " + literal(rowText(model.recent.head, t)[0]));
		for (const row of model.recent.rows) taskBlock(out, row, CHAT_ENDED_FACTS, t);
	}
	if (model.patrol !== null) {
		const patrolState = model.patrol.head.state === null ? null : ROLE_MARK[model.patrol.head.state.role] + model.patrol.head.state.text;
		const patrolHeading = [model.patrol.head.name, patrolState].filter((part) => part !== null && part !== "").join(" · ");
		const [, ...caption] = rowText(model.patrol.head, t);
		const rhythmPart = model.patrol.rhythm === null ? [] : [t("panel.patrol.rhythm", {
			n: model.patrol.rounds.length,
			summary: model.patrol.rhythm.summary.map((s) => s.text).join(" · ")
		})];
		const captionLine = [...prose(caption), ...prose(rhythmPart)].filter((part) => part !== "").join(" · ");
		out.push("", "## " + literal(patrolHeading));
		if (captionLine !== "") out.push(captionLine);
		for (const item of model.patrol.runs) out.push(patrolRunLine(item, t));
		for (const alert of model.patrol.progress?.alerts ?? []) out.push("- ⚠ " + literal(alert));
	}
	if (model.footer !== null) out.push("", "---", literal((model.footer.bad ? "⚠ " : "") + model.footer.text));
	return out.join("\n");
}
/** One Markdown table cell: a literal `|` would open a column, so escape it. */
const cell = (text) => text.replace(/([\\`*_[\]<>|])/g, "\\$1").replace(/[\r\n]+/g, " ");
/**
* `/dispatch-stats`: a table by default (the WeChat channel passes tables through its
* Markdown filter; `plain` is the bar fallback for a client that shows the pipes).
* The title carries the total and live count; the table carries the ended-task rows.
* No trailing prose: the only caveat is the column header's "API estimate", and the
* chip's chart layer keeps the one-line "not subscription quota" note.
*/
function statsText(view, t, plain = false) {
	const hasRows = view.agents.length > 0;
	const title = view.title + " · " + view.window + (hasRows ? " · " + (view.totals.live > 0 ? t("stats.title.countLive", {
		n: view.totals.tasks,
		live: view.totals.live
	}) : t("stats.title.count", { n: view.totals.tasks })) : "");
	const out = ["# " + literal(title)];
	if (view.empty !== "") {
		out.push("", literal(view.empty));
		return out.join("\n");
	}
	if (!hasRows) {
		out.push("", literal(view.headline), "", literal(view.footnote));
		return out.join("\n");
	}
	if (plain) {
		out.push("", literal([t("stats.tokens", { tokens: view.totals.tokensText }), t("stats.costEstimate", { cost: view.totals.costText })].join(" · ")));
		for (const agent of view.agents) {
			out.push("", literal(agent.label + "  " + bar(agent.share * 100) + "  " + agent.tokensText + " · " + agent.costText));
			const parts = [
				t("stats.table.settled") + " " + agent.settled,
				t("stats.table.done") + " " + agent.done,
				t("stats.table.partial") + " " + agent.partial,
				t("stats.table.unfinished") + " " + agent.unfinished,
				...agent.live > 0 ? [t("stats.card.live", { n: agent.live })] : []
			];
			out.push(literal(parts.join(" · ")));
		}
		return out.join("\n");
	}
	const header = [
		t("stats.table.agent"),
		t("stats.table.doneSettled"),
		t("stats.table.partial"),
		t("stats.table.unfinished"),
		t("stats.table.tokens")
	];
	const row = (label, a) => [
		label,
		a.done + "/" + a.settled,
		String(a.partial),
		String(a.unfinished),
		a.tokensText + " · " + a.costText
	];
	const width = (text) => Array.from(text).reduce((n, ch) => n + (/\p{Mark}/u.test(ch) ? 0 : /[\p{Script=Han}\p{Script=Hangul}\p{Script=Hiragana}\p{Script=Katakana}、-〿！-～\p{Emoji_Presentation}]/u.test(ch) ? 2 : 1), 0);
	const rows = [
		header,
		...view.agents.map((a) => row(a.label, a)),
		row(t("stats.table.total"), view.totals)
	].map((cells) => cells.map(cell));
	const widths = header.map((_, i) => Math.max(3, ...rows.map((cells) => width(cells[i]))));
	out.push("");
	rows.forEach((cells, r) => {
		out.push("| " + cells.map((value, i) => {
			const spaces = " ".repeat(widths[i] - width(value));
			return i === 0 ? value + spaces : spaces + value;
		}).join(" | ") + " |");
		if (r === 0) out.push("|" + widths.map((w) => "-".repeat(w + 2)).join("|") + "|");
	});
	return out.join("\n");
}
// src/chat.ts
/**
* OpenClaw entry: `/dispatch-list` prints the task chip's provider panel —
* every provider's allowance, each agent's live tasks, what just ended,
* patrol — as one chat message. The same balance services and queue reader as
* the dsh gateway (desk.ts), the same view model as the sidebar (panel.ts),
* drawn as text (text.ts). Glue only: nothing about the panel is decided here.
*
* OpenClaw loads this package through `plugins.load.paths` (the plugin manifest
* beside package.json names the command; package.json lists this entry). A
* registered command bypasses the model and answers only allowlisted senders.
* Telegram's menu spells it /dispatch_list; OpenClaw matches `-` and `_` alike.
*
* Keys: the balance services resolve a credential reference (DEEPSEEK_API_KEY,
* MINIMAX_API_KEY) against this seam first and then the environment; here the
* seam is the gateway's own config `env` block. Claude and Codex read their
* own login files, MiniMax falls back to the gateway config as in dsh.
*/
/** Credential references resolved against the gateway config's `env` block (the balance services then fall back to process env). */
function gatewayCredentials(config) {
	return { async resolve(ref) {
		const env = config?.env;
		const value = env !== null && typeof env === "object" ? env[ref] : void 0;
		return typeof value === "string" && value !== "" ? { value } : void 0;
	} };
}
/** The reply for one read of both halves (the test seam: tests/decision_studio_plugin.spec.js compares it with the panel). */
function dispatchListText(input, t, now) {
	return panelText(panelModel(input, t, now), t);
}
function parseStatsArgs(raw) {
	let days = 7;
	let since = null;
	let patrol = false;
	let plain = false;
	for (const token of raw.trim().toLowerCase().split(/\s+/).filter(Boolean)) {
		if (token === "patrol") {
			patrol = true;
			continue;
		}
		if (token === "plain") {
			plain = true;
			continue;
		}
		if (token === "table") {
			plain = false;
			continue;
		}
		if (token === "all") {
			days = null;
			since = null;
			continue;
		}
		const rolling = /^([1-9]\d{0,2})d$/.exec(token);
		if (rolling) {
			const n = Number(rolling[1]);
			if (n > 365) return null;
			days = n;
			since = null;
			continue;
		}
		const date = /^(\d{4})-(\d{2})-(\d{2})$/.exec(token);
		if (date) {
			const [y, m, d] = [
				Number(date[1]),
				Number(date[2]),
				Number(date[3])
			];
			const at = new Date(y, m - 1, d);
			if (at.getFullYear() !== y || at.getMonth() !== m - 1 || at.getDate() !== d) return null;
			days = null;
			since = token;
			continue;
		}
		return null;
	}
	return {
		query: {
			days,
			since,
			patrol
		},
		plain
	};
}
/** The `/dispatch-stats` reply: the chip's stats view as one table (or its bar fallback). */
function dispatchStatsText(stats, t, plain = false) {
	const view = statsView(stats, t);
	if (view === null) return t("stats.unavailable", { message: stats?.error || "—" });
	return statsText(view, t, plain);
}
function register(api) {
	const config = api.pluginConfig ?? {};
	const t = createTranslator(dictionaries[config.locale ?? "zh"] ?? dictionaries.zh);
	let balances = null;
	let queue = null;
	api.registerCommand({
		name: "dispatch-list",
		description: t("panel.title"),
		acceptsArgs: true,
		handler: async (ctx) => {
			const force = (ctx.args ?? "").trim() === "refresh";
			const workspace = ctx.config?.agents?.defaults?.workspace ?? process.env.CLAWOCK_WORKSPACE ?? join(homedir(), ".openclaw", "workspace");
			balances ??= createBalanceReader(gatewayCredentials(ctx.config), config);
			queue ??= createTaskQueueService(taskQueueConfig(config, workspace));
			const [balance, tasks] = await Promise.allSettled([balances.get(force), queue.get(force)]);
			const why = (reason) => (reason instanceof Error ? reason.message : String(reason)) || t("balance.unknownError");
			return { text: dispatchListText({
				balances: balance.status === "fulfilled" ? balance.value : null,
				balanceError: balance.status === "rejected" ? why(balance.reason) : null,
				queue: tasks.status === "fulfilled" ? tasks.value : null,
				queueError: tasks.status === "rejected" ? why(tasks.reason) : null
			}, t, Date.now()) };
		}
	});
	api.registerCommand({
		name: "dispatch-stats",
		description: t("stats.command"),
		acceptsArgs: true,
		handler: async (ctx) => {
			const parsed = parseStatsArgs(ctx.args ?? "");
			if (parsed === null) return { text: t("stats.usage") };
			const workspace = ctx.config?.agents?.defaults?.workspace ?? process.env.CLAWOCK_WORKSPACE ?? join(homedir(), ".openclaw", "workspace");
			queue ??= createTaskQueueService(taskQueueConfig(config, workspace));
			return { text: dispatchStatsText(await queue.stats(parsed.query), t, parsed.plain) };
		}
	});
}
export { register as default, dispatchListText, dispatchStatsText, parseStatsArgs };
