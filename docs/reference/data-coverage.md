# Data coverage and health

Sources are independent operators, not URL counts. A mirror of the same filing
adds an access route, not independent financial evidence. Coverage varies by
instrument: a provider listed below does not promise every new IPO or ETF.

| Surface / entry | Assets and fields | Sources and independence | Failure behavior |
|---|---|---|---|
| US quotes (`analyze-us`, `us-quotes`) | US stocks/ETFs: price, prior close, day change, range, volume | Nasdaq, Eastmoney, Finnhub, Yahoo, Alpha Vantage, Polygon, Tencent; key-dependent providers require existing credentials | Completeness/freshness-ranked fallbacks; missing requested tickers prevent whole-leg write; incomplete data explicitly flagged |
| HK quotes (`analyze-hk`) | HK stocks/ETFs: price, prior close, range, volume | Tencent + Eastmoney cross-check; Stooq and Yahoo fallback | Disagreement is surfaced; OHLC-only Stooq cannot invent a previous close; new IPO coverage may effectively be Tencent-only |
| Daily / intraday bars (`bars`, quant, intraday recommendations) | Registered equities, ETFs and underlying indices; OHLCV and sessions | Tencent daily plus asset-specific history providers; intraday provider coverage is separate | Canonical merge rejects conflicts and records them; gaps and stale sessions reported by integrity; no invented bars |
| FX (`fx`) | USD/HKD conversion | Frankfurter (ECB), ExchangeRate-API Open, Yahoo | 4h cache; Open API checks base, success and provider age; all routes fail → explicitly stale cache, then explicitly labelled peg estimate; cached-only readers return unavailable when absent |
| Gold DCA (`clawock-gold-fetch`) | 000217 CNY fund NAV & accounting, SGE Au99.99 domestic spot (CNY/g), London spot XAU/USD (USD/oz), USD/CNY reference FX, and counterfactual London-gold DCA simulation | 000217 NAV: Eastmoney `lsjz` → Danjuan → Sina Fund (independent operators); realtime estimate: Eastmoney `fundgz` (display-only); domestic spot: Shanghai Gold Exchange (`sge_quotation_daily_new`, exchange primary); London spot live: Tencent `hf_XAU` → Swissquote Bank public BBO (independent operator); London spot daily history: Sina `GlobalFuturesService` XAU (COMEX futures `GC00Y` retired as spot substitute); USD/CNY: Frankfurter (ECB) → ExchangeRate-API Open (live fallback) | Ground-truth ledger fields (`principal_invested`, `units_held`, `reconciled_date`) are never overwritten; incomplete NAV history refuses write; Swissquote BBO leaves unavailable day change/high/low/prior close as `null`; failed XAU spot history never substitutes COMEX futures and retains prior spot points with exact `points`, `as_of`, and `status=retained`; `dca_equiv` explicitly marks `stale=true` with `as_of` and surfaces in dashboard data-health |
| Fund flows (`fundflow`) | Provider-covered HK/US instruments; daily classified order-size net flows | Eastmoney only (one operator) | `status=unavailable` on empty/failed response, not zero flow; source and latest data date included. This is vendor-classified order flow, not audited institutional cash movements |
| Financial statements / fundamentals (`fundamentals`, `filings`) | HK/US issuer periods: revenue, profit, EPS, margins, balance/cash-flow items | Eastmoney for HK/US; SEC XBRL for US (independent access, issuer-reported facts) | Empty Eastmoney result is explicitly unavailable; US exchange-suffix retry is the same source; SEC needs a configured identifying contact, not an API key. ETFs require underlying look-through |
| Disclosures / catalysts | US SEC forms, HK announcements, earnings and official event dates | SEC submissions/full-text, Nasdaq/Finnhub mirrors, HKEXnews, Tencent; mirrors do not count as new underlying facts | Source status and publication time retained; date-only mirrors cannot manufacture acceptance times |
| Macro (`macro`) | VIX, 10Y yield, DXY, HSI/HSTECH, SPX, Nasdaq Composite, F&G and Fed releases | Stooq/Tencent/Yahoo according to symbol; Cboe official VIX fallback; CNN; Federal Reserve | `coverage` reports each quote's availability/date independently. A current SPX cannot hide stale VIX. New-producer snapshots recheck series dates on brief read and omit bad rows |
| Official yield curve (`macro`) | 14 Treasury par maturities from 1 month to 30 years, 10Y−2Y and 10Y−3M in basis points | US Treasury public CSV, independent of Yahoo; also supplies the dated 10Y fallback | No interpolation of missing tenors; same-date spreads only; max 7 calendar-day observation age, explicit dates account for bond holidays |
| Personal analyst research (`fundamentals --analysts`) | US issuer recommendation counts and already-reported quarterly EPS estimate/actual/surprise | Existing Finnhub free key; two requests per issuer, cached 24h | Private stdout/ignored cache only; denied/rate-limited/missing states explicit; historical EPS estimates are not forward consensus |
| Personal credit spread (`macro --credit-spreads`) | Moody's Baa corporate yield minus 10Y Treasury, percentage points and bps | FRED public CSV, no key required for this download | Private stdout/ignored cache only; observation date/lag preserved; over 7 days is stale; not high-yield OAS |
| Volatility structure / tail risk (`macro`) | Cboe VIX (30-day), VIX9D, VIX3M, SKEW; same-session VIX/VIX3M ratio | Cboe official daily CSVs (one independent operator, four series) | Requires latest completed US session; missing prior session means unknown change; mismatched dates mean no ratio. Daily closes, not intraday ticks or return forecasts. Included in brief context; three added indices shown with dates |
| News / attention / statements | Per-issuer HK/US headlines, publication times, market flashes; public-person statements | Tencent, Eastmoney, Google News RSS, Yahoo RSS, 同花顺, Finnhub; DeepSeek/Tavily search; individual statement sources | Per-source status, cache windows and evidence timestamps. DeepSeek/Tavily search requires existing credentials |
| Portfolio risk (`portfolio-risk`, `integrity`) | Exposure, concentration, underlying leverage, beta, range/stop checks, cash and P&L reconciliation | Derived from ledger, canonical bars, registry and FX; not another independent data vendor | Missing evidence stays unknown; integrity distinguishes arithmetic errors, quote warnings and rejected bar conflicts |

## Attention source coverage

The scheduled scan reads bilingual Google News RSS. Arctic Shift could not
supply a complete community sample. The public Reddit JSON and RSS routes
returned 403 and 404, and no approved Data API credentials were configured.
Archived observations remain readable. Daily research no longer requires
forum counts or extends the old series with news volume.

Serenity uses the exact handle query `"aleabitoreddit" when:2d` through the
media radar. These are secondary reports, subject to the 48-hour publication
filter. Substack feed and index access varied by runner, and neither an
authenticated subscription nor a paid X integration is required.

## Health entry points

- `clawock integrity`: ledger conservation, missing quotes, previous-close
  coverage, dated canonical bars, conflicts and source distribution. Its CLI
  writes an audit artifact; `portfolio.integrity.check(path)` is the read-only API.
- `clawock validate-sidecar macro|sentiment|…`: publication shape and usable
  coverage gates. Macro accepts partial coverage, but never a new snapshot with
  zero healthy market quotes. See `publish/artifacts.py` for each sidecar.
- `strategies.plugins.morning_scans.Scans`: file freshness, market-session gate,
  then per-series filtering and coverage in the brief's macro reading.
- `ops/system_check.py`: host/configuration, scheduled scan delivery, calendar
  horizon, benchmark freshness, read budgets and publication checks.
- Dashboard data-health card: generated-file freshness, per-source/per-series
  sub-source health (`health_state`: `ok` / `market_closed` / `degraded` /
  `stale` / `missing` / `unknown`), integrity, product delivery and scheduled
  jobs. A recent file timestamp alone is not proof that all its upstream series
  worked; `compute_build_status` inspects `influencer_feed.json`, `macro.json`,
  `sentiment.json`, `us_news_digest.json`, `em_news.json`, and
  `portfolio.json#gold_dca` directly so sub-source failures surface as
  `degraded` (watch) while weekend/holiday pauses read as `market_closed`.

## Source contracts and gaps

Cboe CSVs are linked from its [historical data page](https://www.cboe.com/tradable_products/vix/vix_historical_data/).
Only latest closes, their genuine previous closes and provenance are retained;
full downloaded history is not archived by this scanner. Fetches have 10-second
timeouts and at most four concurrent macro tasks. No account or subscription is
created. Refer to [third-party data](../legal/third-party-data.md) for rights.

ExchangeRate-API's [Open API](https://www.exchangerate-api.com/docs/free) updates
daily and requires attribution: **[Rates by ExchangeRate-API](https://www.exchangerate-api.com/)**.
It replaces exchangerate.host's key-required endpoint. The returned base must be
USD and the provider update must be no more than 96 hours old. It is a daily
reference conversion rate, not an executable FX quote.

Remaining coverage gaps include reliable HK IPO backup quotes, independent
order-flow definitions, forward analyst consensus/revisions, publicly
redistributable credit spreads, a non-Yahoo DXY backup (Stooq now requires a JS
challenge; Eastmoney `100.UDI` intermittently 502s; Fed `DTWEXBGS` is a
different broad trade-weighted index and must not be relabeled as ICE DXY), and
a second independent daily-history provider for London spot XAU/USD (COMEX
futures `GC00Y` was retired rather than relabeled as spot). Private credit and
historical analyst readings are available through the commands above; the
official Treasury curve is public, and the Gold DCA chain now has independent
no-key backups for 000217 NAV (Danjuan, Sina Fund), London spot live quote
(Swissquote BBO), and USD/CNY live rate (ExchangeRate-API Open). Do not relabel
futures, different indices, short interest or news sentiment as substitutes for
those fields. A proposed paid route needs instrument coverage,
licensing/redistribution terms and a current vendor quote; no subscription,
registration or contractual commitment is made by this code.

### Hong Kong cross-sectional factor history

Cross-sectional factors use the market-specific Tencent forward-adjusted
endpoint and require a `qfqday` series. A 420-session request on 2026-12-01
returned adjusted rows for 7 of the 15 configured Hong Kong instruments,
including the leveraged proxy. For 00020, 01384, 02513, 03032, 03033,
03317, 06682 and 09678, the provider returned HTTP 200 and success with 221
to 420 `day` rows and no `qfqday` rows. These instruments are reported as
`empty_history` and excluded from price-based factor inputs, reducing Hong Kong
coverage. The adjusted-only gate protects relative returns from unverified
corporate-action discontinuities.

Re-evaluate the gap when the endpoint returns a usable adjusted series for
those symbols, or when an alternate provider can supply comparable adjusted
OHLCV with verified corporate-action treatment and suitable usage terms. A
provider change also requires rechecking the pre-registered evidence gate.

## Free accounts and low-frequency use

The implementation reuses an existing Finnhub key from the environment or the
workspace `.api_keys`; it does not create duplicate accounts to increase quota.
An analyst query uses two calls per issuer per 24 hours. Missing credentials,
403 entitlement refusals and 429 responses are distinct; no premium endpoint is
silently substituted. Free usage can still have personal-use restrictions.

- [Finnhub terms](https://finnhub.io/terms-of-service) restrict redistribution of
  data **and derived results**. New analyst output remains private and is not
  added to brief contexts, public JSON, historical snapshots or scheduled jobs.
- [FRED BAA10Y notes](https://fred.stlouisfed.org/series/BAA10Y) identify Moody's
  copyright. The private command preserves that series identity and definition;
  it is not a public dashboard feed. The public CSV needs no FRED API key.
- [Treasury data](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve)
  provide all 14 maturities in one request per macro scan, without registration.
  The correct path is `/resource-center/data-chart-center/`, not
  `/resource-center-data-chart-center/`.
- [Alpha Vantage](https://www.alphavantage.co/support/#api-key) offers a free
  25-request/day key. Its Treasury endpoint works with the existing key, but
  using one official CSV avoids spending separate calls per maturity. A generic
  free plan does not entitle every endpoint.
- [Twelve Data Hong Kong](https://twelvedata.com/exchanges/xhkg) requires Pro+;
  its Basic free US quota does not provide general HK coverage.
- [EODHD free EOD](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes)
  advertises one year of history, 20 calls/day and no card requirement. This is a
  candidate for a separately verified HK close, not an implemented live-price
  replacement; symbol identity, observation time and account entitlement still
  require an actual returned quote.

These private commands are opt-in and write no `assets/data` output. Cache files
live in `.cache/private-market-data/` with mode 0600 and a 24-hour TTL; failed
refreshes never masquerade as successful cached reads. Do not copy their results
into public artifacts without the relevant redistribution permission.

## Quote quality and previous close

The previous-close resolution below describes US quotes (`market_data/us_quotes.py`).
HK quote cross-check and session handling are owned by `market_data/hk_analysis.py`;
its providers do not use this Polygon chain. Quality flags distinguish price,
previous-close and range availability.

- `prev_close` 由 Polygon 历史收盘接口独立获取（带日期戳）。常规回退链：Polygon 历史 → API pc 字段（不同于当前价）→ 从 API dp% 反推（绝对值 > 0.01%）→ 保留现有（正数、不同于当前价，且 `prev_close_date` 精确等于行情所属时段的上一交易日）→ 当前价作为前收。没有「3 天内」的宽松窗口。
- 盘后若 Polygon 返回的是本交易日正式收盘价，先据此校正当前价，再重建前收：优先保留日期精确等于上一交易日的现有正数前收，其次从 API dp% 反推；两者都不可用时保留本日收盘价作为前收（当日变动为 0）。
- `prev_close_date` 字段同步写入 portfolio.json，可验证前收来自哪个交易日
- 报价质量拆成三个互不替代的字段，而不是一个「不完整」布尔：
  - `quote_incomplete_prev_close`：回退链没能给出日期匹配的前收（包括最后一步 `pc = c` 的占位），**场次涨跌不可算**；有前收时即使日内区间缺失也不置这一位。
  - `quote_incomplete_range`：provider 这次没给日内 high/low（或给的是更早场次的 print），持仓里的 `day_high/day_low` 只由本地累积器和采样价推得，**不能当官方区间读**；它不影响现价相对前收的涨跌。
  - `quote_stale_asof`：价格本身是更早场次的 print（所有 provider 都失败时的最后回退），只用于估值。当日涨跌和开盘／高低点留空，恢复时从本场报价重新积累区间。
  - `quote_incomplete` 仍保留为三者的聚合位，供旧数据/旧读者使用。`session_change_pct()` 只被 `quote_incomplete_prev_close` / `quote_stale_asof` 否决；`STALE_PRICE` 仍对三种缺口逐条报警，措辞分开。
- Nasdaq `/info` 的 `keyStats.dayrange`（低 - 高）作为日内区间来源；缺失或无效仍标区间缺口，不用现价制造 OHLC。无需另拼无场次时间戳的 `/summary`；开盘价缺失时仍保留原采样口径。US 保留已有前收时同时验证质量标志与场次日期，旧聚合缺口、占位前收、旧 print 不会因再次刷新变成可信基准。前收仍由既有回退链解析，并由 `PREV_CLOSE_SESSION` 对 canonical bar 复核。
- 面板「场次涨跌」走 `session_change_pct()` 的报价口径；持仓当日盈亏走 `portfolio/math.day_pnl` 的成交/前收口径。刷新成功本身不能消除报价质量标志，缺前收或旧场次不能当成可靠的零涨跌。

## SEC access

`market_data/filings.py` uses SEC submissions and company-facts APIs. Configure
a real identifying contact through `SEC_USER_AGENT`; no API key is required.
The client throttles to eight requests per second, below SEC's ten-request limit,
and caches ticker-to-CIK mappings for seven days. A missing CIK is unavailable
coverage, not an issuer with no filings. This source does not replace quotes.

## Web 搜索 provider

DeepSeek Search 与 Tavily 是**并列**的两个 web 搜索源（kcn 2026-10-18：并发一起用，谁都不是谁的备份，也不退役）。
`clawock web-search`（`clawock.evidence.web_search`）一次查询**同时**问两边，输出按 provider 分节、各自带 `status`；
一个源 `unavailable`/`empty` 只描述它自己，不改变另一个源的结果。代码里没有「A 失败才问 B」的分支：
`web_search.search_all` 对每个 provider 各起一个并发调用，结果按 provider 存放，合并时每行保留 `provider`。

| provider | 接入 | 限额 | 节流在哪里 |
|---|---|---|---|
| DeepSeek Search/Fetch | `market_data/deepseek_search.py`，`POST https://api.deepseek.com/v1/tools/search`、`/v1/tools/fetch`，Bearer 同 DeepSeek chat key | 无 credits 预算；**账号级 QPS：Search 5、Fetch 5**（与 key 无关，与模型并发独立；Fetch 另有按目标域名的 QPS）；¥5 / 1000 次**成功**请求（Search 结果为空、Fetch 无正文不计费） | 本机所有进程共用一把文件锁限速（`~/.cache/clawock/deepseek-search/<endpoint>.json`，每秒 ≤5 次起跑）；408/429/5xx 在调用方 deadline 内最多重试 3 次，400/401/402/403/404/413 不重试（官方规则） |
| Tavily | `skills/tavily-search/scripts/search.mjs` / `extract.mjs` | 免费档 **1000 credits/月**全局共享，按 bucket 切：brief 300 / report 280 / intraday 120 / research 100 / extract 80 / default 60 | 脚本自己的 credit 账本（`~/.openclaw/tavily-credit-ledger.json`，预留式扣费，超额 exit 0 返回 unavailable）+ 各调用方的调用策略 |

**各入口的调用策略（按 provider 分别定）**

| 入口 | DeepSeek | Tavily |
|---|---|---|
| 盘中 Tier 2 `live_sources`（盘中 / 简报 / 报告共用） | `deepseek_search` 源：每档每个发行人/指数主题一次（`after:` 限窗口，20 分钟 TTL），单次 ≤12 个请求 | 不接（每档每票会烧掉 intraday 桶） |
| 盘中 Tier 3 `anomaly_search`（只在有异动时） | 每只异动票每档刷新一次（25 分钟 TTL） | 每只异动票**每个交易日一次**，`--bucket intraday`；120 credits/月 ÷（22 天 × 2 市场）≈ 每市场每天 2–3 只 |
| 简报 Step 3 板块全景、`tavily_resolution_queue` | 同一条 `clawock web-search` 里并发；同行/催化可另跑 `--providers deepseek` | 每个去重 theme 一次 + 队列事件，`--bucket brief` |
| 人工对话 / 开收盘报告 / swarm review | 随时可用 | 开收盘或真事件，`--bucket report` / `research` |
| 盘中 cron 模型自己补查 | `--providers deepseek` | 禁止 |

**取 key**：`DEEPSEEK_API_KEY` 环境变量（OpenClaw 配置的 `env` 段导出给 cron 与会话）→ DSH 凭据存储（可用 `CLAWOCK_DSH_CREDENTIALS` 指定）。key 不进日志与卡片。
Tavily 用 `TAVILY_API_KEY`（OpenClaw `env`；host cron 没有 env 时同 DeepSeek 一样回退宿主 dsh 凭据 `refs:` 段）。

**结果怎么读**：DeepSeek 的 `date` 只有日精度时落在北京时间 00:00（UTC 16:00），归一化为 `filed_date`，卡片写「今日发布、时刻未知」而不是盘中实时；
`date` 为 null 的结果在 live sources 里丢弃（无法判新旧）。`authority`(0–4，−1 未知) 与 `rerank_score`(0–3) 原样保留在行上，
**不**直接当作分级：券商行情页常被打 3 分。分级只看站点（`live_sources.host_grade`：交易所/监管 = primary，Reuters/财新/证券时报/东财等 = authoritative，股吧等论坛 = soft），
行情页/个股概览页（标题只有名称+代码，或含「股价、新闻」「Stock Price, Quote」）丢弃。

**覆盖边界**：DeepSeek 搜的是它自己的索引。雪球、富途、微信公众号这类 JS 渲染或反爬页面，搜索最多给索引摘要，`--fetch` 常返回 404；
不能因为接了搜索就算覆盖了这些源，拿不到要明说缺口。

**计费**：直连 Search/Fetch 按成功请求计费；自北京时间 2026-11-01 起，
agent 会话中的服务端 Search/Fetch 也按次计费。空搜索/无正文 Fetch 的规则见上表。

### Exa 补查与证据边界

港美收盘 `report-run` 默认各预取一次 Exa Lite 公开宏观线索，条件是配置了本机密钥、
研究器为 mcode、策略允许研究且不是 dry-run。给报告进程设置 **`CLAWOCK_EXA_CLOSE=0`**
即可停用，下次启动生效。手动补查仍用 `clawock web-search '公开事件名' --providers exa --days 3 -n 5 --json`，
也可指定 `deepseek,tavily,exa`。CLI 默认仍为 DeepSeek 和 Tavily。异动搜索与 Fetch 不变。
仅本机工作区 `.api_keys` 由 `load_api_keys` 读取 EXA_API_KEY。

`harness.close_links` 使用固定主题与域名，和 prepare 并行。取数不等待，超过 6 秒的结果丢弃；
这是采纳期限，不能取消已经计费的请求。预取先于休市、预检失败与无异动判断，均可能消耗一次。
按交易所时区和 session_date 过滤至当日收盘（含半日市），去掉已有链接，调用原冲突检查。
仅给实际运行的 mcode 最多两条 HTTPS 链接和时间，不导入网页正文，不扩大研究步骤或条数。
仍由研究员核验后按原 normalise、filter_for_context、证据绑定和提交校验处理。
未返回、超时、429、额度用完或缺密钥时沿用原研究输入。研究耗时可能因选取不同材料变化。

**调用估算**（按 22 个排程日，每次 Lite $0.004；反事实列按每市场每档一次、无限额计算，
各行可以重叠，不应直接相加。串行请求按下表实测约 0.33–0.60 秒估算，未测尾延迟。）

| 入口 | 假设全开时每日请求及月费 | 实际默认增量 |
|---|---|---|
| live_information 晨报双市场和六档市场报告 | 2+6，$0.704；逐标的会再放大 | 0 |
| 六档 mcode 研究 | 0–6，最高 $0.528；模型自带工具不读 CLI 默认值 | 港美收盘各 1，合计约 $0.176/月，无网络等待 |
| macro、sentiment、influencer、news digest | 主周期分别 1、1、2、1，共 $0.44，另计重试；情绪与摘要若按 N 个标的各需 N 次 | 远端工作流无本机密钥，均 0 |
| 盘中预检 | 港 8、美冬 8 夏 10，合计 16/18，$1.408/$1.584；异动另按需逐标的 | 0 |
| 晨报未决事件、deferred 复核 | 每日 Q 个查询约 $0.088 × Q/月 | 0，显式选择另计 |

全开只算 live 和盘中就需 24–26 次/日，远超共享的 4 次；直接扩展 PROVIDERS_ORDER
还会触及 anomaly_search 独立的双源 runner。收盘预取相隔数小时，远低于基础 QPS，
账户余额与自定义限制仍未知。扩围前建议观察至少 20 个实际研究档，按市场核对
cron-runs 的 research.exa（status、elapsed_s、dated、eligible、matched，后者为通过过滤的
同 URL 数，不能推断因果）。建议按时可用率 ≥90%，至少 20% 档有匹配，逐条核验无错日误引，
与前期同档比较无新增超时、引用失败或明显耗时回归后再扩至开盘。未产出 research 回执的
预检另查本机 SQLite 调用数，预算按实际尝试核对。

查询会发给 Exa，只输入公开主题，禁止传持仓、私有研究、提示包或账户信息。

`market_data.exa_search` 调用 Lite，一次最多 5 条，每条取前 500 字符，
`evidence.web_search` 展示 160 字符。默认滚动 3 天，可选 1–31 天。
本机同一用户共享 `~/.cache/clawock/exa/search.sqlite`，查询仅存摘要哈希，
结果含公开片段。缓存 15 分钟，读出复核窗口，按 URL 去片段去重，保留查询参数。
SQLite 写事务先占额度，滚动 24 小时最多 4 次，至少间隔 1 秒，失败也计次，
未完成或失败后暂停新请求 15 分钟。过期记录在后续访问时清理；清库或换用户会重置预算。
连接/读取超时 2/5 秒，无重试或跳转。缺 key、限额、异常或全数无效均为 unavailable，
成功零条才是 empty。其他来源可独立使用。按每次 $0.004 估计，日 $0.016，30 天 $0.48，
不含其他工具费用。账户另设消费上限，不能假定免费余额或多机共享本地预算。

结果是待核候选。仅保留带时区且窗口内的 publishedDate、标题和 HTTP(S) 链接，
用原站域名作 publisher，沿用 host_grade 和来源禁用策略。核验正文、文章时间和发行人后，
由原研究流程将 title、publisher、published_at、url 交给 research_records.normalise，
通过原报告校验后才能引用对应研究记录。不得直接把片段、生成摘要或午夜时间戳当成同场事实。
未向报告自动写入 refs。历史同场研究需另外限定开闭市 UTC 边界并回查原件。

| 现有链路 | 补查取舍 |
|---|---|
| live_information 按入口选用 Google News、Yahoo RSS、同花顺、东财、DeepSeek、SEC、HKEX；primary_disclosures 另查交易所和镜像 | RSS 缺正文，最新公告分页和时间精度有限。可搜 SEC 附件、跨语言文章，仍以原始披露时间为准 |
| mcode research 用 web_search/web_fetch 输出结构化研究；晨报未决事件队列用双源 web-search；research-inbox deferred 留待复核 | 仅人工补查高影响未决项，避免把模型检索失败解释为无事发生，不自动推进复核状态 |
| macro 用 Yahoo、Cboe、财政部、CNN、Fed RSS；sentiment 用双语 Google News；influencer 有原帖 RSS 和新闻代理 | 可补事件背景，不能填补价格、收益率或证明本人发言；转载可能重复 |
| news_digest 优先 Finnhub，缺失、失败或空才走 Google News | 有少量结果仍可能漏报；仅补查具体事件，避免全组合逐档付费 |

**小样本验证（2026-12-29，单次墙钟秒数，非 SLA）**

| 请求 | HTTP 200 响应与局限 | 秒 | costDollars.total 美元 |
|---|---|---:|---:|
| /search auto，Apple FY25 Q4，10/29–11/02 UTC，apple.com 与 sec.gov | requestId、resolvedSearchType、searchTime、results；3 条均有 id/title/url/publishedDate/text，无 author，含 SEC EX-99.1 | 0.429 | 0.007 |
| /contents，Apple 同期新闻稿 | results、statuses、searchTime；有 author 字段及 500 字符正文 | 0.232 | 0.001 |
| /answer，同期公布日期 | answer、citations，部分引用没有日期 | 1.050 | 0.005 |
| /search lite，騰訊控股 2025年第三季度 業績 Tencent，11/10–15 UTC，hkexnews.hk 与 tencent.com | 4 条全是腾讯云社区，无港交所原件 | 0.329 | 0.004 |

另用 Federal Reserve monetary policy December 2026 US rates 同轮按 7 天、每源 5 条比较。
DeepSeek 4 条、Tavily 5 条，加入 Lite（0.60 秒，按价估 $0.004）后独立 URL 9→14，
有 published_at 的 4→9。各源时间过滤语义不同，仅衡量候选覆盖，未验证召回率或索引延时。
四次回执合计 $0.017，含对照的 Exa 费用估计 $0.021。

[Search](https://exa.ai/docs/reference/search) 支持 includeDomains/excludeDomains、
startPublishedDate/endPublishedDate（ISO 8601）。两次搜索计费细项均为 neural；
当前枚举没有独立 keyword/neural 选项，精确关键词需回查正文。Lite 查索引，无法保证实时抓取。
[Contents](https://exa.ai/docs/reference/get-contents) 可按 URL 取 text、highlights、summary，
支持 PDF 和 maxAgeHours。按页按内容类型各 $0.001。Search 前十条 Lite/Auto 每千次
$4/$7，超出每千条 $1，Auto 另取 AI 摘要每千页 $1。Answer 每千次 $5。
[旧 Research](https://exa.ai/docs/reference/deprecations) 已退役（410），未调用；
deep-lite/deep 每千次 $12，异步 Agent 可按 effort 或 ACU 和工具计费，本次未启用。
[限流](https://exa.ai/docs/admin/billing) Starter/Developer/Growth 普通搜索与 Answer
为 10/25/50 QPS，Contents 均 100，Deep 与 Agent 为 5/12/25，Agent 并发 50。
[价格](https://exa.ai/docs/admin/pricing) 与账户实际余额、单 key 限额需分开核对。


## Historical holdings reconciliation v1

This policy covers offline reconstruction only (#4236). Preserve signed
inputs, raw snapshots and authorizations. Keep derived rows in a separate
versioned ledger with source hashes and an as-of date. Exclude reconstructed
rows from point-in-time research, order generation and cash-flow statistics.

1. Start each book and instrument at its earliest verifiable snapshot.
   Prefer recorded trades and documented opening balances. When history is
   missing, use the first observed closing quantity and unit basis as an
   **estimated opening balance** at that close, after any recorded activity.
   Carry it forward once. Where a later reconstruction explains an earlier
   shortfall, apply only the missing opening units before the recorded trades
   and mark their date as estimated. Report any remaining difference.
   A basis derived from the holding itself has no independent verification.
2. Use raw prices for book checks. Adjusted series are research inputs.
   Preserve source rows, retrieval times and hashes. Require an issuer or
   exchange notice and matching broker evidence for the effective local
   session, positive new and old unit counts and cash terms. Quarantine
   ambiguous actions and manual adjustments until reconciled. Price gaps
   alone establish no action.
3. Key actions by book, instrument and action ID. Ignore identical duplicates.
   Preserve revisions, isolate conflicts and replay from the effective
   session after resolution. Apply an opening split before session trades,
   then use broker sequence and stable event ID. Require explicit sequence
   for intraday actions. Keep record, effective and settlement dates separate.
4. For quantity Q and total basis C, compute X = Q × new / old with exact
   rational arithmetic. Preserve C and use C / X per unit for positive X.
   A split alone changes neither cash nor realized profit. For example,
   5 units costing 120 in a 1-for-2 consolidation become 2.5 at 48 each.
5. Retain fractions unless the broker confirms disposal. For a disposed
   fraction F, reserve C × F / X as its basis (24 for 0.5 above). At
   settlement record one linked cash-in-lieu event in the confirmed currency.
   Realized profit equals net proceeds less reserved basis. Deduct fees and
   withholding once, round only final postings to currency minor units using
   half-even rounding and assign residual basis to retained units. Leave
   unsettled proceeds unknown. Never synthesize a sale or an FX conversion.
6. Reconcile quantity before cost. Record skipped cost checks explicitly.
   Rebuilding from the same inputs must reproduce the same balances.

### Freshness and review boundaries

- Portfolio integrity emits RECONCILIATION_DUE for missing, invalid, future or
  30-day-old cash and gold statement dates. Compare actual balances and gold
  units with the statement before advancing the baseline. Quotes, estimated
  purchases and same-book conservation cannot confirm broker balances.
- Open risk acknowledgements receive a review deadline after ten days, even
  during adaptive deferral. Earlier escalation and valid overrides retain
  priority. Review never authorizes trading.
- Morning execution detection reads the newly settled trigger under the ledger
  lock. Untriggered or unevaluable rows do not establish execution. Schema 0
  conversation records use accounting, not plan evaluation.
- After exhausted model throttling the news digest carries digest_mode
  metadata_only with fresh evidence and no investment interpretation.
  Unavailable
  sources remain missing, never synthetic zeros.
