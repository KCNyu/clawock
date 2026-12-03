---
layout: default
title: 盘前深度简报｜2026-12-03 周四 08:03 HKT
description: "clawock 盘前深度简报 2026-12-03：港股 + 美股真实持仓的多空辩论、量化因子、风控硬闸与决策校准。"
---

# 盘前深度简报｜2026-12-03 周四 08:03 HKT

<div class="brief-card brief-lede" markdown="1">

今天做三件事：把 RKLX 这条最贵的杠杆腿换成 1x RKLB，敞口不变但停掉每日重置；00100 和 SPCH 在反弹里各削一截，把两个最大的集中度降下来；07226 维持不动——和上次提这条硬止损比，今天没有实质变化，它的横盘衰减是已测算的三只杠杆腿里最低的。剩下几只今天没有需要动手的理由。

**反方**：反方最强的一句：这本账本的主动建议一次都没执行过，已执行率 0.0，另有 14 条永远验不了；而被动持有 118 次里执行了 117 次 0.9915。如果今天这几条动作也停在纸面上，那么真正该改的不是每天重提一次，而是止损规则本身。另外，集中度是唯一能在今天被核对的硬事实，剩下所有的判断都还押在反弹能延续上。

</div>

## 今天做什么

<div class="brief-card" markdown="1">

### 今日动作 · 信心与判定

<div class="brief-entries" markdown="1">

- **RKLX** · **cut** · 信心 59% · <span class="verdict verdict-bearish">🔴 看空</span>

  <span class="entry-meta">risk_reduction + decay_cost + factor_concentration · risk_rebalance · risk_rule</span>

  **理由**　RKLX 同时挂着两条必须执行的闸：杠杆硬止损越线，加上标的破 200 线并波动过热构成的制度红区。它的横盘衰减在已测算的三只杠杆腿里最高 12.47%，而美股腿的绝大部分敞口压在同一个 SpaceX 因子上 88.11%，账上没有第二个可分散的地方。减的方向是换成同因子 1x，不是清仓，所以这条只写卖出腿，买腿在同一组里换入 RKLB。这是纪律性再平衡，不是看空 RKLB。

  **评估**　硬止损与制度红区同时挂着，今天按方向换成同因子 1x：卖出腿清掉这条 2x，买腿换 RKLB，敞口不变

  **最强反方**　标的 RKLB 还在 MA20 上方、RSI 中性，5 日反弹背后有真实的订单故事，而这条腿最近两次选择不动都赚到了钱，在反弹高点卖出正是这个账本最常犯的错

  **下一证据**　RKLB 的 CFO 减持进展，以及 FOMC 之后的利率路径

  **判定**　同一条腿今天必居其一：制度说减，短线说留；我选减，因为它每月横盘衰减最高，而且这条硬止损已经挂了 141 天，三个出口一个都没走过

  **证伪条件**　RKLB 收复 200 日线并且波动回到上限以内，制度转绿，这笔减仓的前提消失。

- **RKLB** · **add_only_on_trigger** · 信心 50%

  <span class="entry-meta">risk_reduction + decay_cost · risk_rebalance · risk_rule</span>

  **理由**　—

  **假设**　同因子换 1x：敞口不减，RKLB 的反弹照样吃得到，只是停掉 2x 每日重置的成本；这笔买的是结构，不是方向。

  **方法**　按换仓额度上限除以 RKLB 12-02 收盘价换算整手，取上限内能买下的最大手数，买不满的余量留现金。

- **07226** · **hold_and_watch** · 信心 55% · <span class="verdict verdict-neutral">⚪ 中性</span>

  <span class="entry-meta">decay_cost + regime_amber · risk_rebalance · risk_rule</span>

  **理由**　今天和上次重提这条硬止损的那天相比，没有实质变化：制度仍是 amber 没有切换，恒科还在 200 线下 -22.9%，也没有任何 07226 的一手事件。已测算的三只杠杆腿里它的横盘衰减最低 1.42%，标的 RSI 偏低 38.9，继续等比换一条更贵的杠杆腿划算。维持不等于可以加：硬闸没结的票加仓是关着的。这套打法本身什么时候不成立，我盯的是制度转绿——恒科收复 200 日线并且波动回到上限以内，那时该换回 2x，而不是继续拖。

  **评估**　硬止损挂着 112 天没结，今天维持不动的理由不是舍不得砍，而是和上次重提相比没有实质变化：制度仍是 amber、没有切换、没有一手事件，标的也没跌穿关键位

  **最强反方**　这只票历史上砍仓的赢面明显高于持有，一直不动等于把一个早已触发硬止损的仓位无限期展期

  **下一证据**　恒科的 200 日线与 20 日波动，以及下一份港交所披露里有没有 07226 的一手事件

  **判定**　已测算的三只杠杆腿里它横盘衰减最低，恒科 RSI 偏低；把它留着等制度转绿，比每天换进一条更贵的杠杆腿划算

  **证伪条件**　制度转绿（恒科收复 200 日线且波动回到上限以内）就换回 2x；反过来恒科跌破前低，这条就该重提。

- **00100** · **trim_on_rebound** · 信心 60% · <span class="verdict verdict-mixed">🟠 分歧</span>

  <span class="entry-meta">concentration_trim + rebound_trim · core_position · risk_rule</span>

  **理由**　00100 占港股腿 41.3%，高过 35% 的单名复核线，现货超限的规矩是不补仓、借反弹分批。它这周从低位反弹 27.3%，正好是分批的窗口。这一笔只减到复核线以内 34.54%，不是减完。左档加仓实验今天不用：同一只票已经超了单名复核线，先解决集中度，不先加。

  **评估**　本周它从低位反弹，是港股腿里唯一正收益的名字；按单名复核线该在反弹里分批减，这一笔只减到线以内，不清仓、不补仓

  **最强反方**　它是港股腿唯一在涨的仓位，也可能是这轮反弹里唯一有真故事的 AI 标的；在它身上先动手，容易变成在底部卖

  **下一证据**　下一份一手披露里的收入与推理订单进展，以及解禁是否带来大额减持

  **判定**　这只票历史上减仓十一次赢七次，持有十三次只赢三次；同一个动作桶在别的票上基础率也只有不到三成，所以既不补仓也不大砍

  **证伪条件**　如果反弹只是单日脉冲、次日就跌回去，这笔分批减就变成了在底部砍唯一在涨的腿。

  **与登记策略不同**　卖出没有已升级事件支持；主动动作没有催化、登记形态或风控规则

- **SPCH** · **trim_on_rebound** · 信心 62% · <span class="verdict verdict-mixed">🟠 分歧</span>

  <span class="entry-meta">concentration_trim + chase_high_fade + factor_concentration · risk_rebalance · risk_rule</span>

  **理由**　SPCH 占美股腿 82.25%，是整个组合里风险份额最大的名字。它和 SPCX 的相关系数几乎是 1 0.999，名义两只票，实际是一笔仓。它今天收在日内区间的顶部 90.7，而追高这个牌面在 5 日窗口的命中率是 0.61。这一只没有可授权的 1x 换仓落点，所以这一笔是削敞口不是换仓。卖出所得留着等非农 2026-12-04 和 FOMC 2026-12-09 的方向。复核线要减到几乎清仓 283 股，那等于结掉摊本的仓位，我不会一次做到：先削四分之一，等合并传闻有一手落地或出局的硬证据再决定下一步。

  **评估**　它在反弹里收在日内区间顶部，占美股腿八成以上；今天削四分之一并留现金，合并传闻有一手落地之前不再加也不再削

  **最强反方**　合并传闻一旦落地，2x 是最短的路；SPCX 在 MA20 上方、RSI 中性，SPCH 这周涨得比标的多，这正是 2x 该有的样子

  **下一证据**　合并是否有一手披露，以及 SPCX 的 20 日高与 5 日低

  **判定**　这本账对这只票的历史偏向减仓：减仓四次赢三次，持有十三次只赢四次；更要紧的是账上将近一半的美股风险其实是一笔仓，它和 SPCX 几乎完全相关，把绝大部分敞口压在一个传闻上不值得

  **证伪条件**　SPCX 收复 20 日高并站稳，这笔削仓就不该做；如果它先跌穿 5 日低，剩下的部分要跟着一起考虑。

  **与登记策略不同**　卖出没有已升级事件支持

</div>

</div>

<div class="brief-card" markdown="1">

### 下一节点

1. 09:00 HKT：看 00100 与 SPCH 是否开在 12-02 收盘价之上，两个减仓动作按触发价走；00100 若直接跌回收盘价下方，这一笔今天不动，等下一次反弹。
2. 09:30 HKT：盯 07226 与 03033 的价差。2x 腿单日再跑输 1x 腿一个百分点以上，就把维持的说法重新拿出来谈。
3. 21:30 HKT：非农数据前一个美股盘前，只看 SPCH 是不是还在日内高位区；合并没有一手披露之前不再削，也不加。
4. FOMC 决议与记者会当天 2026-12-09 的美股收盘后：RKLB 仍收在 200 日线 77.073 下方就继续持有 1x，收复则按制度转绿的规则换回 2x。
5. 全天：港股腿浮亏继续扩大时，以恒科是否跌破前低 3367.15 为准，重提 07226。

</div>

<div class="brief-card" markdown="1">

### 持仓外新标的（待研究）

研究收件箱共 59 项；仅突出新候选与到期复查。

- HK 00857 · 能源：到期复查 / 暂缓（最近发现 2026-11-16）

- HK 09926 · 医疗保健：新候选 / 待看（最近发现 2026-12-03）

tencent_hk 缺少有效报价 5/2759；missing_current_session_quote, invalid_quote

eastmoney_hk 缺少有效报价 2759/2759；eastmoney_request_failed

双源合并后 5 票未完成筛选，逐票原因见 missing

港股：按证据中的成交价/收盘口径生成研究候选，不发布原始行情；仍须 entry-gate。

Nasdaq 公开快照，行情时间未核验；目标价/评级缺失，候选不授权交易

</div>

## 我的看法

<div class="brief-card" markdown="1">

### 多空对辩

**看多**

多头案：合并传闻还在发酵，标的和 2x 腿一起往上走；存储股反弹把 07709 的 5 日涨幅推到 59.1%；00100 从低位反弹 5 日 27.3%，是港股腿里唯一在涨的名字。这两天 RKLX、07709、SPCH 都在给正收益，现在砍它们等于砍掉正在兑现的 beta。恒科虽然还在 200 线下，但两个 1x 腿已经和 2x 的 07226 分道扬镳——昨天 07226 跌 -2.44%，03033 只跌 -1.37%，差额就是每日重置的成本，先降杠杆留 1x 是对的方向。

**看空**

空头案：组合的年化波动、最大回撤和夏普都在告警区。分散度 1.423 说明十个名字只有 4.64 个有效名字。SPCH 与 SPCX 的相关系数 0.999，它们根本是同一只票。RKLX 一条腿每月横盘就白付 12.47% 的衰减。主动建议的历史战绩是 20 集、胜率 0.45，区间跨零，能站得住的只有纪律性减仓。

**魔鬼代言人** — 攻击的共识：杠杆腿只要标的在反弹就该继续拿，硬止损挂着不动是已被验证过的耐心

我攻击的是最强共识：标的在反弹，硬止损挂着不动已经被证明是对的。这轮反弹里 RKLX、07709、SPCH 都赚钱，于是站着不动被当成方法论。但那三笔赢的是直线上涨里的 2x，而 RKLX、07226、SPCH 这三条腿在横盘里每月合计要付掉 18.14% 的衰减。执行数据更直白：主动建议一次都没被执行过，另有永远验不了的一批；被动持有几乎次次照做。账本上从来没有为纪律付过钱，最近两周的赢全部来自标的，不来自这个打法。

</div>

<div class="brief-card" markdown="1">

### 风险官三票

**Aggressive（抓 upside） · 今日首位表态**

反弹还没走完，砍早了会踏空：RKLB 在 MA20 上方、RSI 中性 54.3，标的的订单故事还在；合并若真落地，SPCH 的 2x 是最短的路。我今天可能错在把风险当方向，在反弹中途收敞口，然后看着 2x 腿再翻一倍。

**Conservative（保本 derisk）**

回撤不是信号，是结构：美股腿的有效押注只有两个多，SPCH 一只贡献的风险份额是 0.37888。非农与 FOMC 决议这两件事之前，先把同因子暴露削掉、余下现金；少赚的代价是机会成本，扛住的代价是又一次深回撤。

**Neutral（拍中线）**

逐票拍：07226 维持不动，衰减最低、恒科偏低、没有实质变化；00100 在反弹里减到复核线以内；SPCH 削四分之一并留现金；RKLX 按方向换成同因子 1x，RKLB 作为落点；03032 与 03033 两个 1x 腿不动，因为它们是现在唯一不付杠杆成本的敞口；02208、CRCL、SPCX 不动，理由分别是回购在跑、估值没到便宜、传闻没有一手落地。

</div>

<div class="brief-card" markdown="1">

### 分析师四格

<div class="brief-entries" markdown="1">

- **00100**

  <span class="entry-meta">-75.78% / RSI 38.4 / 趋势OFF · 已破吊灯止损 / 距 MA200 -77.20%</span>

  **Fundamentals**　港股大模型公司，本代没有 EDGAR 口径，基本面只能靠公司公告与卖方预期，没有可比的季报。

  **Sentiment**　软情绪为主：7 日 reddit 提及 0，热度没起来，新闻多为转述，权重低。它这周涨得比板块快，按 price-in 读法更接近已在价，所以不拿消息面当加仓理由。　《新浪网·》（新浪网，2026-12-02T14:07:00+00:00）

  **Cross-Market**　隔夜美股 AI 硬件在分化：纳指小跌，港股 AI 的反弹没有独立的隔夜确认，更多是自身题材在走。

- **02208**

  <span class="entry-meta">-53.53% / RSI 40.9 / 趋势OFF · 已破吊灯止损 / 距 MA200 -41.70%</span>

  **Fundamentals**　风电整机制造商，收入靠招标与交付节奏，本代没有可比的季报口径，回购是唯一硬的资金面事实。

  **Sentiment**　没有 reddit 讨论、没有热门新闻；回购是硬事件但只作用于股本，不改变行业景气，权重放在基本面而不是消息面。　《關於回購公司股份的進展公告（公告及通告 - [海外監管公告-其他]）》（HKEXnews披露易，2026-12-02T20:12:00+08:00）

  **Cross-Market**　港股风电不跟美股科技走，隔夜纳指小跌对它没有直接传导。

- **03032**

  <span class="entry-meta">-34.58% / RSI 38.5 / 趋势OFF · 已破吊灯止损 / 距 MA200 -22.80%</span>

  **Fundamentals**　被动跟踪恒生科技指数，没有公司层面的基本面。

  **Sentiment**　没有讨论热度；南向连续净买入属于流量数据，不构成动作理由。　HSTECH 的消息：《港股午评：恒生指数跌1.10% 恒生科技指数跌1.92%》（东方财富，2026-12-02T13:41:15+00:00）

  **Cross-Market**　隔夜纳指小跌、恒科前一日下跌，两边同向，没有跨市场背离。

- **03033**

  <span class="entry-meta">-32.57% / RSI 38.7 / 趋势OFF · 已破吊灯止损 / 距 MA200 -23.00%</span>

  **Fundamentals**　被动指数产品，没有公司基本面，收益完全取决于指数与费率。

  **Sentiment**　没有热度；南向净买入是流量，不构成动作理由。　HSTECH 的消息：《港股午评：恒生指数跌1.10% 恒生科技指数跌1.92%》（东方财富，2026-12-02T13:41:15+00:00）

  **Cross-Market**　与隔夜纳指同向，恒科前一日下跌，两条腿的驱动一致。

- **07226**

  <span class="entry-meta">-52.57% / RSI 38.9 / 趋势OFF · 已破吊灯止损 / 距 MA200 -22.90%</span>

  **Fundamentals**　2x 恒科杠杆产品，没有基本面口径，只有标的指数与每日重置的结构成本。

  **Sentiment**　没有独立消息面，恒指与恒科的报道都是行情复述，不构成证据。　HSTECH 的消息：《港股午评：恒生指数跌1.10% 恒生科技指数跌1.92%》（东方财富，2026-12-02T13:41:15+00:00）

  **Cross-Market**　隔夜纳指小跌、恒科下跌；同一天它跌得比两个 1x 腿更快，差额就是杠杆成本本身。

- **07709**

  <span class="entry-meta">+4.28% / RSI 50.3 / 趋势未知</span>

  **Fundamentals**　2x 单一存储标的杠杆产品，基本面看 SK 海力士的资本开支与 HBM 定价。

  **Sentiment**　reddit 没有讨论；新闻是回购与集体反弹这类软消息，方向偏正但权重低，不能拿来当加仓理由。　SKHY 的消息：《Lighter在Robinhood Chain上线天然气、原油及SK海力士等10个永续合约市场》（TradingView，2026-12-02T15:48:23+00:00）

  **Cross-Market**　韩股存储是独立于美股科技的一条线，它这周的走向跟纳指没有联动。

- **CRCL**

  <span class="entry-meta">-42.08% / RSI 32.9 / 趋势OFF · 已破吊灯止损 / 距 MA200 -41.00%</span>

  **Fundamentals**　最新 10-Q 三季度摊薄每股收益 0.84 美元，连续三个季度为正；现金 1699951000 对应的是回购与结算承诺，账面本身是薄的对赌。

  **Sentiment**　有一条偏负面的估值评论（大幅下跌之后仍被认为偏贵），加上监管推迟的消息；没有 reddit 热度，属低权重信息，但方向偏负。　《Circle, Coinbase stocks in focus as Fed flags possible rule delay》（Yahoo财经，2026-12-02T21:02:00+00:00）

  **Cross-Market**　加密与稳定币这条线现在跟着美股风险偏好走，昨晚纳指小跌，它没有独立于指数的驱动。

- **RKLX**

  <span class="entry-meta">-55.72% / RSI 54.3 / 趋势OFF / 距 MA200 -24.00%</span>

  **Fundamentals**　标的 RKLB 有 10-Q 口径，积压订单是它最实的一条基本面；2x 产品本身没有基本面。

  **Sentiment**　reddit 没有讨论；新闻是同业对比与管理层减持这类软消息，权重低但方向偏负。　RKLB 的消息：《Redwire vs. Rocket Lab: Which Space Infrastructure Is a Better Buy for 2027?》（Yahoo财经，2026-12-02T22:50:02+00:00）

  **Cross-Market**　航天板块隔夜整体偏强，报道集中在同业比较而不是需求变化；它跟纳指的联动是次要的。

- **SPCH**

  <span class="entry-meta">-34.29% / RSI 51.2 / 趋势未知</span>

  **Fundamentals**　标的 SPCX 有 Q3 10-Q，资产与经营现金流都在扩张，但它是靠一级市场定价，公开季报不代表二级价格公允；SPCH 本身没有基本面。

  **Sentiment**　reddit 有几条讨论，集中在护城河与合并溢价，属于软情绪；另有放弃大额补贴的负面消息，方向混杂，权重都不高。　SPCX 的消息：《SpaceX and Tesla Could Announce a Merger Soon. Here’s What I’m Doing With SpaceX's Stock.》（The Motley Fool，2026-12-02T22:46:01+00:00）

  **Cross-Market**　航天与卫星互联网这条线独立于宏观、隔夜偏强；美股腿的风险不在指数，在这一条因子。

- **SPCX**

  <span class="entry-meta">-5.17% / RSI 51.2 / 趋势未知</span>

  **Fundamentals**　Q3 10-Q 显示资产与经营现金流都在扩张，一级市场定价与二级价格脱节是主要风险。

  **Sentiment**　reddit 的几条讨论集中在护城河与合并溢价，属于软情绪，不能当动作理由。　《SpaceX and Tesla Could Announce a Merger Soon. Here’s What I’m Doing With SpaceX's Stock.》（The Motley Fool，2026-12-02T22:46:01+00:00）

  **Cross-Market**　商业航天这条线跟美股指数的相关性弱，主要跟发射与卫星互联网的事件相关。

</div>

</div>

## 这本账现在什么样

<div class="brief-card" markdown="1">

### 双币账本（HK + USD 不能直接相加）

**🧭 Regime**: risk_off · 宏观给的是风险收缩：恐惧与贪婪的读数落在 fear 档，两大指数同向下行。组合层同时亮着另一盏灯——有效押注只有 2.01 个。美股腿 88.11% 的敞口是同一个 SpaceX 因子。港股腿 55.72% 是同一个恒科因子。今天的动作不是看空谁，是把这三个数字背后的同因子暴露收一收。

**FX**: USDHKD = **7.8364**（Frankfurter，抓取于 2026-12-03T00:03:21.004752+00:00）

```
真实总浮亏: USD$-11,609.95  ≈  HKD$-90,980.20
  ├─ HK 段: HKD$-77,360.30  (-64.21%)
  └─ US 段: USD$-1,738.03  (-36.66%)
HK 现金: 2,390 HKD | US 现金: 178.35 USD
```

</div>

<div class="brief-card" markdown="1">

### 集中度

| Leg | HHI | 判定 | Top2 | 腿总值(原币) |
|---|---|---|---|---|
| HK | 0.310 | 🔴 危险集中 | 76.30% | 43,123 |
| US | 0.689 | 🔴 危险集中 | 92.00% | 3,004 |

HK 估值依据：成本结转 0 只，占可计值合计 0%；无法估值 0 只。均为账本报价估值。
- 00100：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 02208：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 03032：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 07226：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 03033：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 07709：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
报价估值不代表新鲜度已核验；来源和场次沿用同代账本。
US 估值依据：成本结转 0 只，占可计值合计 0%；无法估值 0 只。均为账本报价估值。
- CRCL：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
- RKLX：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
- SPCX：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
- SPCH：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
报价估值不代表新鲜度已核验；来源和场次沿用同代账本。

</div>

<div class="brief-card" markdown="1">

### 风控硬闸

HK 估值依据：成本结转 0 只，占可计值合计 0%；无法估值 0 只。均为账本报价估值。
- 00100：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 02208：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 03032：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 07226：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 03033：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
- 07709：报价估值（Tencent Dec 03 08:03 HKT · 2026-12-02）
报价估值不代表新鲜度已核验；来源和场次沿用同代账本。
US 估值依据：成本结转 0 只，占可计值合计 0%；无法估值 0 只。均为账本报价估值。
- CRCL：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
- RKLX：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
- SPCX：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
- SPCH：报价估值（Finnhub Dec 02, 2026 19:03 ET · 2026-12-02）
报价估值不代表新鲜度已核验；来源和场次沿用同代账本。

**这类建议的历史命中率**（T+1，假设成交）：`cut` 53.1% (146胜/129负, n=275, 未触发 8) · `trim_on_rebound` 57.5% (42胜/31负, n=73, 未触发 65)　— 命中率不是执行理由，是读这条建议时的先验

open **3** / overridden 0 / unacknowledged 3 / oldest 141d / decision_overdue 3

在私聊回复「风险待复查」查看编号，可确认承担、设到期豁免或请求重新评估。

| 闸 | 标的 | 严重度 | detail | breach_id |
|---|---|---|---|---|
| leveraged_hard_stop | 07226 | critical | 07226 浮亏 -52.6% ≤ 硬止损线 -18% | risk-4ab7eff27f15 |
| leveraged_hard_stop | RKLX | critical | RKLX 浮亏 -55.7% ≤ 硬止损线 -18% | risk-0a0af7ae3b3a |
| regime_delever | RKLX | high | 🧭 RKLX=2xRKLB 标的破200线 (-24.0%)+波动 122% 过热 → 杠杆制度 red | risk-17fa752f4860 |

**directive**: ⛔ 1 仓位硬闸 + 2 杠杆止损触发。硬止损与 regime_delever 在无 may_stand 或有效 durable override 时，必须在 Judge 段出对应动作(driven_by=risk_rule,纪律性再平衡,不算听消息、不受 risk_on HOLD 默认约束)；单名/杠杆敞口/相关集群/β 四类上限必须逐条回应：减仓，或写明理由的持有，超限期间不得加仓；regime 对其余主动 call 只是策略参考。登记策略倾向2x→1x 同因子换仓，也可说明理由后卖出持有现金；买腿遵守处方(见各 action)。

**长期未执行 · 自适应**（证据由账本算，今天提不提由模型判断，护栏到了必须提）

<div class="brief-entries" markdown="1">

- **07226** · leveraged_hard_stop · 挂 112 个日历日

  <span class="entry-meta">risk-4ab7eff27f15</span>

  **你的做法**　被要求减仓期间反向买入 2 次（最近 2026-11-16）

  **今天**　模型判断今天维持，不重提

  **护栏**　浮亏 ≤ -66.7% 或到 2026-12-24 必须重提

- **RKLX** · leveraged_hard_stop · 挂 141 个日历日

  <span class="entry-meta">risk-0a0af7ae3b3a</span>

  **你的做法**　被要求减仓期间反向买入 1 次（最近 2026-11-06）

  **今天**　模型判断今天重提

  **护栏**　浮亏 ≤ -82.2% 或到 2026-12-23 必须重提

- **RKLX** · regime_delever · 挂 36 个日历日

  <span class="entry-meta">risk-17fa752f4860</span>

  **你的做法**　被要求减仓期间反向买入 1 次（最近 2026-11-06）

  **今天**　必须重提：需减额 184 → 292 USD（≥1.5×）

  **护栏**　需减额 ≥ 276 USD 或到 2026-12-23 必须重提

</div>

00100：按计划触发价 111.3 HKD 卖 40 股，减仓后 HK 腿支配度 34.54%，不高于 35% 复核线；达到该线需卖 40 股，卖后剩 120 股。（账本取本次简报生成时，其余持仓价格不变，卖出款留现金；仅情景计算，不强制减仓。）

SPCH：按计划触发价 7.72 USD 卖 80 股，减仓后 US 腿支配度 77.65%，仍高于 35% 复核线；达到该线需卖 283 股，卖后剩 37 股。（账本取本次简报生成时，其余持仓价格不变，卖出款留现金；仅情景计算，不强制减仓。）

</div>

<div class="brief-card" markdown="1">

### 加仓面（收盘确认）

candidate **0** / wait 0 / reject 0　·　技术突破(收盘站上前 20 日高且未过热,收盘确认)即 candidate,一手公告升级措辞;回踩中(低于 20 日高、守在 5 日低上)有正向消息支持也可 candidate,跌破 5 日低即失效,仓位不超探索档;证据分级 一手>权威>软消息/情绪,杠杆产品只凭软消息不升级;thesis 红线触发 reject,纪律动作未了结降级为 wait 并写明;左侧(低于 20 日高 ≥2 ATR、MA200 上方、非杠杆)只作观察 wait,给首档与失效位、不给尺寸。三态都不是下单授权。

**今天没有 candidate 的原因**：全部持仓收盘未站上前 20 日高，最接近的三只：SPCX/SPCH -5.2%、RKLX（标的 RKLB） -14.2%、07709（标的 SKHY） -14.7%（突破是唯一有回测边缘的加仓形态，#819）

_没有任何名字进入加仓读数区间_

**这类建议的历史命中率**（T+1，假设成交）：`add_only_on_trigger` 35.7% (20胜/35负, n=56, 持平 1, 未触发 12)　— 命中率不是执行理由，是读这条建议时的先验

**三个证据族的开机状态**（任意两族成立才授权试探仓；两族没上线时「任意两族」就退化成「必须追涨」）：

| 证据族 | 状态 | 还差 | blocker |
|---|---|---|---|
| price_relative_factor | ⏳ 预热中 | price_coverage 0.5384615384615384/0.8 | price_coverage、clustered_edge、membership_history |
| price_relative_peer | ⏳ 预热中 | — | dates、hit_rate_ci、signed_residual_ci |
| point_in_time_information | ⏳ 预热中 | — | — |

_冷启动期：单族 + 价格确认 + 非杠杆 ⇒ 半个试探仓（policy `cold_start_single_family_enabled`）；计数器填满后此例外自动失效_

</div>

<div class="brief-card" markdown="1">

### 回本测算

| Ticker | 浮% | 2x chop drag/月 | 回本需 | 半年窗含 drag 等效标的需 |
|---|---|---|---|---|
| 00100 | -75.80% | — | +312.90% | — |
| RKLX | -55.70% | 12.47% | +125.80% | +118.40% |
| 02208 | -53.50% | — | +115.20% | — |
| 07226 | -52.60% | 1.42% | +110.80% | +51.50% |
| CRCL | -42.10% | — | +72.70% | — |
| 03032 | -34.60% | — | +52.90% | — |
| SPCH | -34.30% | 4.25% | +52.20% | +40.20% |
| 03033 | -32.60% | — | +48.30% | — |
| SPCX | -5.20% | — | +5.50% | — |

已测算标的（RKLX、07226、SPCH）的月衰减算术和为 18.14%。

注：每行分别给出回本涨幅、已测算的月衰减与半年窗等效标的涨幅。合计仅为已测算行的算术和，没有按组合仓位加权。解读纪律：直线涨→2x 回本更快；横盘→2x 每月白付 decay；再跌→2x 双倍挨打。换 1x 买的是后两种情景的保护，不是回本速度。

</div>

<div class="brief-card" markdown="1">

### 仓位明细

**HK leg**（HKD；报价源 Tencent Dec 03 08:03 HKT）

| 代码 | 股 | 成本 | 现价 | 收盘涨跌(12-02) | 浮% | 浮$ HKD |
|---|---|---|---|---|---|---|
| 00100 MINIMAX-W | 160 | 459.51 | 111.30 | +0.00% | -75.78% | -55,714 |
| 02208 金风科技 | 400 | 14.08 | 6.54 | -0.68% | -53.53% | -3,016 |
| 03032 恒生科技ETF | 200 | 5.41 | 3.54 | -1.39% | -34.58% | -374 |
| 07226 XL二南方恒科 | 8,200 | 3.88 | 1.84 | -2.44% | -52.57% | -16,724 |
| 03033 南方恒生科技 | 1,000 | 5.14 | 3.47 | -1.37% | -32.57% | -1,674 |
| 07709 XL二南方海力士 | 200 | 16.48 | 17.18 | +4.56% | +4.28% | 141 |
| **小计 HK** |  |  |  | 仓位当日 -303 HKD | -64.21% | **-77,360** |

**US leg**（USD；报价源 Finnhub Dec 02, 2026 19:03 ET）

| 代码 | 股 | 成本 | 现价 | 收盘涨跌(12-02) | 浮% | 浮$ USD |
|---|---|---|---|---|---|---|
| CRCL Circle Internet Group | 2 | 87.00 | 50.39 | +1.76% | -42.08% | -73 |
| RKLX Defiance Daily Target 2X Long RKLB | 30 | 22.02 | 9.75 | +1.14% | -55.72% | -368 |
| SPCX SpaceX exposure | 1 | 147.50 | 139.87 | +1.72% | -5.17% | -8 |
| SPCH Leverage Shares 2X Long SpaceX Daily ETF | 320 | 11.75 | 7.72 | +3.49% | -34.29% | -1,289 |
| **小计 US** |  |  |  | 仓位当日 91 USD | -36.66% | **-1,738** |

</div>

<div class="brief-card" markdown="1">

### 大盘趋势（两条腿各自的读数）

| 腿 | 窗口 | 距均线/动量 | 趋势 | 读数 |
|---|---|---|---|---|
| HK · HSTECH | 200日线 | -22.9% | OFF | 趋势OFF：杠杆敞口上限砍半 |
| US · QQQ | 200日线 | -2.7% | OFF | chop |

_regime3=近10日动量分 牛(>+3%)/熊(&lt;-3%)/震荡；trend_on=200日线；US 用 QQQ，共 253 根（≥200，已可判趋势）_

_HK 的趋势闸只收紧 HK 杠杆腿的上限；US 杠杆腿走它自己的 per-name dial_

</div>

<details class="brief-appendix" markdown="1">
<summary>背景与校准</summary>

<div class="brief-card" markdown="1">

### 昨日兑现（2026-11-30 的 plan）

| 票 | Action | Strategy | 计划股数 | 计划信心 | 兑现 |
|---|---|---|---|---|---|
| 07226 | hold_and_watch | risk_rebalance | — | 58% | loss |
| 07709 | hold_and_watch | risk_rebalance | — | 50% | win |
| RKLX | hold_and_watch | risk_rebalance | — | 58% | win |
| SPCH | hold_and_watch | risk_rebalance | — | 55% | win |
| 00100 | hold_and_watch | core_position | — | 55% | loss |
| 00100 | add_only_on_trigger | tactical_entry | 20 | 45% | win |
| 02208 | hold_and_watch | core_position | — | 50% | loss |
| 03032 | hold_and_watch | core_position | — | 52% | loss |
| 03033 | hold_and_watch | core_position | — | 50% | loss |
| SPCX | hold_and_watch | core_position | — | 48% | win |
| CRCL | hold_and_watch | core_position | — | 45% | win |
| ANT | hold_and_watch | core_position | — | 40% | win |
| 03317 | watch | tactical_entry | — | 40% | win |

</div>

<div class="brief-card" markdown="1">

### 同行扫描

<div class="brief-entries" markdown="1">

- **00100** · 上一场收盘 +0.00% · 差距 -1.77pp

  <span class="entry-meta">HK AI 大模型 · 最强同行 03317 迅策 +1.77%</span>

  **判断**　同主题里它是最强的一个，智谱当天跌 -5.93%，它当天持平；强度领先，但这一轮领先没有量能确认，也没有一手公告支撑。

- **02208** · 上一场收盘 -0.68% · 差距 -0.68pp

  <span class="entry-meta">风电 · 最强同行 01798 大唐新能源 +0.00%</span>

  **判断**　5 日略强于同业均值 0.026294，20 日仍落后 -0.059343；同业规则本身样本未达标，只当观测看。

- **03032** · 上一场收盘 -1.39% · 差距 -1.92pp

  <span class="entry-meta">HK 科技指数 1x (HSTECH 标的) · 最强同行 03690 美团-W +0.53%</span>

  **判断**　与 03033 几乎完全同步，同涨同跌，是同一因子的另一条腿，不提供独立信息。

- **03033** · 上一场收盘 -1.37% · 差距 -1.90pp

  <span class="entry-meta">HK 科技指数 1x (HSTECH 标的) · 最强同行 03690 美团-W +0.53%</span>

  **判断**　与 03032 同步，同主题内没有强弱差别，因此不触发任何相对强弱动作。

- **07226** · 上一场收盘 -2.44% · 差距 -2.97pp

  <span class="entry-meta">HK 科技指数 2x leveraged (HSTECH 标的) · 最强同行 03690 美团-W +0.53%</span>

  **判断**　同主题里它唯一带杠杆，和 03033 的差额就是每日重置；昨天它跌 -2.44% 而 03033 跌 -1.37%。

- **07709** · 上一场收盘 +4.56% · 差距 +6.21pp

  <span class="entry-meta">韩国存储芯片 / HBM（港股 2x 产品） · 最强同行 MU 美光科技 -1.65%</span>

  **判断**　同主题只有它一条，没有可比同业；相对强弱只能拿标的 SKHY 对照，而它昨天跑赢标的那部分是杠杆结构的结果，不是选股的结果。

- **CRCL** · 上一场收盘 +1.76% · 差距 -0.39pp

  <span class="entry-meta">稳定币 + agent 支付 · 最强同行 HOOD Robinhood Markets, Inc. +2.15%</span>

  **判断**　稳定币同业里它不算最弱，可比名单里 HOOD、COIN、BKKT、PYPL 各有涨跌，它处中位，没有相对强弱信号。

- **RKLX** · 上一场收盘 +1.14% · 差距 -0.82pp

  <span class="entry-meta">RKLB 2x leveraged · 最强同行 ASTS AST SpaceMobile +1.96%</span>

  **判断**　它跑赢了标的 RKLB，那是 2x 结构的结果而不是选股结果；换成 1x 之后这一栏不再提供信息。

- **SPCH** · 上一场收盘 +3.49% · 差距 +1.53pp

  <span class="entry-meta">SpaceX 2x leveraged (商业航天) · 最强同行 ASTS AST SpaceMobile +1.96%</span>

  **判断**　它和 SPCX 是同一笔仓，相关系数接近 1；今天它涨得比标的快，差额是杠杆而不是选股。

- **SPCX** · 上一场收盘 +1.72% · 差距 -0.24pp

  <span class="entry-meta">商业航天 (火箭发射 + Starlink 卫星互联网) · 最强同行 ASTS AST SpaceMobile +1.96%</span>

  **判断**　同业里 ASTS、IRDM、BKSY 各有涨跌，它这周处中位；它和 SPCH 不构成两个独立信号。

</div>

</div>

<div class="brief-card" markdown="1">

### 板块全景

| 板块 | 持仓 | 上一场收盘 | 位置 | 板块 Top | 归因 |
|---|---|---|---|---|---|
| 稳定币 + agent 支付 | CRCL | +1.76% | 第 5/11 | DT Dynatrace, Inc. +3.93%、BSY Bentley Systems, Incorporated +3.43%、HOOD Robinhood Markets, Inc. +2.15% | — |
| 商业航天 | RKLX | +1.14% | RKLB 第 7/11 | HEI 海科航空 +3.32%、ASTS AST SpaceMobile +1.96%、NOC 诺斯罗普格鲁曼 +1.92% | — |
| 商业航天 (火箭发射 + Starlink 卫星互联网) | SPCX | +1.72% | 第 4/11 | ATEX Anterix Inc. +5.72%、CCOI Cogent通信 +3.69%、ASTS AST SpaceMobile +1.96% | — |
| 商业航天 (火箭发射 + Starlink 卫星互联网) | SPCH | +3.49% | SPCX 第 4/11 | ATEX Anterix Inc. +5.72%、CCOI Cogent通信 +3.69%、ASTS AST SpaceMobile +1.96% | — |
| HK AI 大模型 | 00100 | +0.00% | 第 3/7 | 03317 迅策 +1.77%、06682 范式智能 +1.35%、00100 — +0.00% | — |
| 风电 | 02208 | -0.68% | 第 3/5 | 01798 大唐新能源 +0.00%、00916 龙源电力 -0.66%、02208 — -0.68% | — |
| HK 科技指数 1x (HSTECH 标的) | 03032 | -1.39% | 第 4/6 | 03690 美团-W +0.53%、09988 阿里巴巴-W -0.74%、09999 网易 -1.20% | — |
| HK 科技指数 1x (HSTECH 标的) | 07226 | -2.44% | 03033 第 4/6 | 03690 美团-W +0.53%、09988 阿里巴巴-W -0.74%、09999 网易 -1.20% | — |
| HK 科技指数 1x (HSTECH 标的) | 03033 | -1.37% | 第 4/6 | 03690 美团-W +0.53%、09988 阿里巴巴-W -0.74%、09999 网易 -1.20% | — |
| 存储芯片 / HBM (AI 内存) | 07709 | +4.56% | SKHY 第 2/5 | MU 美光科技 -1.65%、SKHY SK海力士 -1.94%、STX 希捷科技 -2.74% | — |

港股两条线分化：恒科这一组里 2x 的 07226 跌得比 1x 的 03033 快，差额是每日重置的成本；同一板块里 00100 是唯一正收益的，而智谱当天跌得更多，强度领先但没有量能确认。美股这边商业航天整体走强，SPCH 涨得比标的 SPCX 快，但这两只是同一笔仓而不是两笔。存储芯片是今天最强的一块：07709 高开之后收在日内区间的下四分之一，而它的标的 SKHY 反而跌了，这种背离靠的是开盘跳空，不可持续。

</div>

<div class="brief-card" markdown="1">

### 大盘速读

VIX **18.38** (-4.57%) · HSI **22,663.35** (-0.60%) · HSTECH **3,540.35** (-1.30%) · SPX **7,401.26** (-0.04%) · 纳指 **24,689.01** (-0.45%) · DXY **104.84** (+0.12%) · F&G **32.4** fear · 10Y **5.08%** · VIX9D **17.76**（2026-12-02 收盘） · VIX3M **20.25**（2026-12-02 收盘） · 数据缺失或过期：Cboe VIX 日线, SKEW, 美债收益率曲线（as_of 2026-12-02T23:20:29.969400+00:00, age 0.7h）

宏观这一夜给的是风险收缩：恐惧与贪婪读数 32.4 落在 fear 档，标普几乎平、纳指小跌。VIX 收在 18.38。10 年美债在 5.076%。恒科前一日跌 -1.3%，与组合两条腿的制度状态一致。近处真正要盯的是非农 2026-12-04 和 FOMC 决议加鲍威尔记者会。这两件之前美股腿的敞口不宜再放大。美元没有明显走强，没有外生冲击，减仓的理由来自组合自己，不来自宏观。

</div>

<div class="brief-card" markdown="1">

### 社交舆情

<div class="brief-entries" markdown="1">

- **CRCL** · 近 5 日 +5.6%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　COIN and CRCL Stock Outlook as Fed’s Bowman Signals GENIUS Act Stablecoin Rules Delay（Cryptonews.net · Wed, 02 Dec 2026 19:23:08 GMT）；Circle Internet Group (CRCL) Stock Looks Overvalued As Earnings Face Scrutiny（Yahoo Finance · Tue, 17 Nov 2026 08:00:00 GMT）；COIN and CRCL Stock Outlook as Fed's Bowman Signals GENIUS Act Stablecoin Rules Delay（CoinGape · Wed, 02 Dec 2026 08:50:23 GMT）

  **信号判断**　有一条偏负面的估值评论（大幅下跌之后仍被认为偏贵），加上监管推迟的消息；没有 reddit 热度，属低权重信息，但方向偏负。

- **RKLX** · 近 5 日 +59.1%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　RKLB 的消息：《Redwire vs. Rocket Lab: Which Space Infrastructure Is a Better Buy for 2027?》（Yahoo财经，2026-12-02T22:50:02+00:00）

  **信号判断**　reddit 没有讨论；新闻是同业对比与管理层减持这类软消息，权重低但方向偏负。

- **SPCX** · 近 5 日 +11.2%

  <span class="entry-meta">Reddit 7 日标题样本 4 mentions</span>

  **新闻**　Prediction: This Is What Tesla Stock Will Do the Day a SpaceX Merger Is Announced（Yahoo Finance · Wed, 02 Dec 2026 17:25:02 GMT）；Ross Gerber Sees No Windfall From Tesla-SpaceX Merger, Expects SPCX Shares to Decline: ‘Tesla 420 Is Coming’（Benzinga · Tue, 01 Dec 2026 09:37:16 GMT）；If SpaceX Absorbs Tesla, What Happens to Your Tesla Shares?（The Motley Fool · Mon, 30 Nov 2026 08:55:02 GMT）

  **信号判断**　reddit 的几条讨论集中在护城河与合并溢价，属于软情绪，不能当动作理由。

- **SPCH** · 近 5 日 +22.3%

  <span class="entry-meta">Reddit 7 日标题样本 4 mentions</span>

  **新闻**　SPCH ETF Price and Chart — CBOE:SPCH（TradingView · Tue, 16 Jun 2026 12:19:19 GMT）；Leverage Shares 2X Long SPCX Daily ETF (SPCH) Latest Press Releases & Corporate News - Yahoo Finance（Yahoo! Finance Canada · Mon, 15 Jun 2026 03:59:10 GMT）；SPCH - Leverage Shares 2X Long SPCX Daily ETF Stock Price and Quote（Finviz · Mon, 15 Jun 2026 13:50:05 GMT）

  **信号判断**　reddit 有几条讨论，集中在护城河与合并溢价，属于软情绪；另有放弃大额补贴的负面消息，方向混杂，权重都不高。

- **00100** · 近 5 日 +27.3%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　Hong Kong-Listed AI Model Duo Surge Over 20%; Goldman Sachs Sets HK$760 Target Price on MINIMAX（BigGo Finance · Fri, 27 Nov 2026 07:36:00 GMT）；MiniMax (00100.HK) is reportedly planning to accelerate the adoption of AI chips from Huawei and Alibaba to reduce its reliance on NVIDIA.（富途牛牛 · Fri, 27 Nov 2026 03:52:37 GMT）；Behind the $6 Trillion Global AI Rout: Inside Hong Kong's AI Trio, Who Will Close the Profitability Loop First?（TradingView · Sun, 22 Nov 2026 08:00:00 GMT）

  **信号判断**　软情绪为主：7 日 reddit 提及 0，热度没起来，新闻多为转述，权重低。它这周涨得比板块快，按 price-in 读法更接近已在价，所以不拿消息面当加仓理由。

- **02208** · 近 5 日 +8.4%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　JPM: Preferred Renewable Energy H Shrs GOLDWIND (02208.HK), GCL TECH (03800.HK) and CGN POWER (01816.HK)（AAstocks · Mon, 18 May 2026 07:00:00 GMT）；Goldwind Science&Technology Co., Ltd. (2208.HK) stock price, news, quote and history（Yahoo Finance Singapore · Sun, 11 Jun 2017 23:29:37 GMT）；GOLDWIND (02208) Analyst Ratings, Stock Forecast and Price Target（Moomoo · Fri, 11 Jul 2025 17:39:18 GMT）

  **信号判断**　没有 reddit 讨论、没有热门新闻；回购是硬事件但只作用于股本，不改变行业景气，权重放在基本面而不是消息面。

- **03032** · 近 5 日 +4.6%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　Hang Seng TECH Index ETF (3032.HK) stock price, news, quote and history（Yahoo Finance Singapore · Sun, 11 Jun 2017 21:58:43 GMT）；Hang Seng Investment Index Funds Series - Hang Seng Tech Index ETF (3032.HK) Stock Price, News, Quote & History（Yahoo! Finance Canada · Wed, 28 Jun 2017 08:03:05 GMT）；\[Brokerage Focus\] Guoyuan Securities: Hong Kong stocks to experience short-term volatility and divergence; maintain a barbell allocation strategy（Moomoo · Tue, 01 Dec 2026 02:51:21 GMT）

  **信号判断**　没有讨论热度；南向连续净买入属于流量数据，不构成动作理由。

- **07226** · 近 5 日 +9.7%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　CSOP Leveraged and Inverse Series - CSOP Hang Seng TECH Index Daily (2x) Leveraged Product (7226.HK)（Yahoo Finance Singapore · Sun, 14 Feb 2021 04:07:13 GMT）；The Hang Seng Index rebounded by 437 points, but a trend reversal is not yet confirmed: Lenovo and Baidu are starting to strengthen, while selling pressure on Hua Hong Semiconductor and Zhipu AI remains. Is it worth chasing Xiaomi and Meituan? How sho（Moomoo · Sun, 06 Sep 2026 07:00:00 GMT）；7226 ETF Price and Chart — HKEX:7226（TradingView · Thu, 10 Dec 2020 06:16:09 GMT）

  **信号判断**　没有独立消息面，恒指与恒科的报道都是行情复述，不构成证据。

- **03033** · 近 5 日 +4.6%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　Zhitong HK Stock Connect Holdings Analysis \| August 26（Moomoo · Tue, 25 Aug 2026 07:00:00 GMT）；CSOP Hang Seng TECH Index ETF (3033.HK) Stock Price, News, Quote & History（Yahoo! Finance Canada · Wed, 15 Apr 2020 04:50:04 GMT）；Hong Kong Stocks Surge but Southbound Funds Flee, Net Selling of HK$21.3 Billion Hits 7-Month High（BigGo Finance · Thu, 05 Nov 2026 08:00:00 GMT）

  **信号判断**　没有热度；南向净买入是流量，不构成动作理由。

- **07709** · 近 5 日 +59.1%

  <span class="entry-meta">Reddit 7 日标题样本 0 mentions</span>

  **新闻**　CSOP SK HYNIX DAILY (2X) LEVERAGED PRODUCT (7709.HK) Stock Price, News, Quote & History（Yahoo! Finance Canada · Thu, 16 Oct 2025 00:05:50 GMT）；CSOP SK HYNIX DAILY (2X) LEVERAGED PRODUCT (7709.HK) stock price, news, quote and history（Yahoo Finance UK · Wed, 15 Oct 2025 07:00:00 GMT）；ETF Market Move \| South Korea Prepares Additional Measures to Stabilize Market; CSOP SK Hynix Daily Leveraged (2x) Product (07709) Opens Nearly 15% Higher（Moomoo · Mon, 30 Nov 2026 01:28:36 GMT）

  **信号判断**　reddit 没有讨论；新闻是回购与集体反弹这类软消息，方向偏正但权重低，不能拿来当加仓理由。

</div>

</div>

<div class="brief-card" markdown="1">

### 名人异动 / 政策风向（0.7h 前）

撞持仓 **0** · 新机会 8 · 板块相关 6

- [新机会] Burry（attack）：据媒体报道，Michael Burry做空Apple、Costco和JPMorgan等被视为“稳健”的大型股票，认为其估值及安全性已遭高估。
- [新机会] Pelosi（buy）：最新国会披露显示，Pelosi持有约300万美元Bloom Energy股份，而SpaceX据报考虑采用其燃料电池技术后股价上涨。
- [新机会] Musk（attack）：据媒体报道，Musk旗下Terafab得州工厂被曝延期，Intel股价随相关报道下跌。
- [板块相关] 洪灏（attack）：据媒体转述，洪灏认为中国经济面临难以持续的状态，核心城市房价要到更后期才会见底。
- [板块相关] 洪灏（endorse）：据媒体转述，洪灏认为恒生指数22000点有支撑，并指出反弹能否延续取决于两项后续因素。
- [板块相关] Musk（neutral）：据报道，SpaceX否认伊朗利用Starlink协助袭击美军，并要求相关媒体撤稿，凸显卫星通信在地缘冲突中的政策风险。

</div>

<div class="brief-card" markdown="1">

### 决策校准

过去 30 天：全体已结算 **51** 个 episode（187 条原始决策）；主动校准样本 **20**；主动口径 Brier 0.2724 vs 常数预测基准 0.2742；主动胜率 45.00%；主动建议执行 0 次、未执行 49 次、判不了 14 次

| driven_by | n | 胜率 | avg benefit | cluster CI95 | edge |
|---|---|---|---|---|---|
| catalyst | 3 | 33.33% | +3.10% | [-4.45%, +14.26%] | — |
| macro | 2 | 50.00% | -0.16% | — | — |
| peer | 2 | 50.00% | -0.86% | — | — |
| risk_rule | 28 | 50.00% | -0.10% | [-2.09%, +2.33%] | — |
| sentiment | 1 | 0.00% | -5.92% | — | — |
| technical | 15 | 46.67% | -0.98% | [-3.73%, +0.91%] | — |

这张表今天只能当方向性参考。主动建议的胜率区间宽到跨零，没有稳定的 edge 可以拿来给仓位加权。更刺眼的是执行：主动那一腿一次都没被执行过，被动那一腿几乎次次照做。也就是说这本账上赢的是被动持有，输的是没被执行的主动建议。信心值上 0.2724 略好于基准 0.2742；上一版计划里的建议信心全部落在中位以下，所以今天的信心我也压在中位以下，不给高分。

</div>

<div class="brief-card" markdown="1">

### 待补

- 跨截面因子与同业残差两层都没通过前瞻验证（价格覆盖、聚类边、成员历史三项不达标），今天不能用排名选票。
- 十个持仓的基线论点全部是空的，没有可对照的历史论点，只能按本次观测判断。
- 港股自动同业发现被关闭，港股同业只有人工名单可比。
- 07709 的横盘衰减没有测算，已测算的只有三只杠杆腿。
- SPCX 与 CRCL 之外的美股一手披露只有最新 10-Q，没有更细的口径。
- 风险视角轮换的计数不在本次数据里，首位风险官按模板默认排序。

</div>

</details>
