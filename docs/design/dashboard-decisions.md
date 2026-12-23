# Dashboard decision map

Read each row from left to right. The section index jumps directly to the named evidence without changing the tab URL. Entries are visible by default when the source is available. Parentheses identify a single disclosure. Absent optional inputs retain their existing unavailable or hidden state.

| View and question | Previous friction | Reading order and access |
| --- | --- | --- |
| Overview · What changed and can I trust it? | Market context interrupted the verdict and its dated brief. | Total P&L, FX, valuation, daily split, spark and one primary statistics metric (expand the rail for the full four-cell breakdown) → verdict, changes and movers (second slide for active gates) → brief date, summary and archive → market indices, relative strength and anomalies → health and jobs (select domain or job) → gold cost, quotes and schedule → search visibility |
| Holdings · Which name needs review? | Movers followed the entire book, campaign and confidence plot. | Movers alongside anomalies → book, count, independent filter pills and compact sort (select a row for technicals, range, limits, recovery, peers, intraday setup, plan, fills and bear thesis) → daily heat (scale label; column titles sort) → weight vs confidence → campaign state and evidence → simulation differences (expand for policy charts) |
| Risk · Which limit binds? | Exposure separated the breach from its policy. The 30-day measures were buried under both regions. | Hard limits, trend, directive and breaches → leverage cap, rationale, trigger, time, re-entry capacity and list → US/HK beta, volatility, Sharpe, margin and alerts → US/HK exposure and source note (expand valuation basis per market) → recovery levels and combined/US/HK extremes |
| Signals · Is the move broad or specific? | Factor tables preceded the regime. Peer evidence followed the news feed. | Regime, warning, freshness, macro and sentiment → factors, RSI, z20, distances, volatility weight and T+0 range, gap and ATR → sector narrative and peers side by side → 14-day calendar, influence feed and 48-hour news. Each source keeps its time. |
| Plan · What condition matters and what contradicts it? | History interrupted the current levels and counterevidence. | Dated levels alongside candidate/wait/reject counts, sizing and shape evidence → bear cases and hidden concentration with sources → timeline (expand older entries) |
| Reflect · Did outcomes support the decisions? | Performance followed a long audit. | Full-period returns, realized/floating split, delta, benchmark freshness, equity and daily/cumulative P&L (market selector) → 30-day grade, behavior, debate, execution vs close, calibration, plan outcomes, triggers, sources and episodes → fills and map (select point for detail) → verification ledger |

## Layout contract

The outer edges are the page gutter pair. Index controls, headings, tables and charts share the inner pair at one border plus one card inset. A split row owns both edges as a unit. At 1024px movers and peers become two equal tracks. Plan places levels and bear cases in two fifths alongside three fifths for the sizing tables. A single populated side takes the full row. Narrow views stack in DOM order. The overview retains its 12 tracks and native swipe deck.

| Existing token | Decision role |
| --- | --- |
| --space-1 / 2 / 3 / 4 / 5 | 4, 8, 12, 16, 24px for label, control, row, group and section. --space-5 → --section-gap |
| --border-subtle | --section-rule for the index and metric rail |
| --fs-xxl / xl / md / xs | 26px at 1.2 for risk values, 19px at 1.4 for section titles, 13px controls and 11px notes. Keep body copy at inherited leading. |
| --glass-panel / --shadow-card | --fill-card and no shadow for detail sheets. Keep the overview focal surface. |
| --fill-inset / --accent-ink | Index actions. Neutral supporting text uses --text-secondary. Positive, negative and amber retain direction and warning semantics with signs or labels. |

Tables keep numeric alignment and local scrolling. Chart boxes retain lazy sizing and legends. Badges carry state, empty rows carry source availability, and disclosures keep provenance adjacent to the value. Index activation moves focus immediately. No entrance sequence or animated reordering competes with a lookup.

The Overview statistics rail is a single disclosure: its compact summary shows one primary metric and expands in place to the full four-cell breakdown without reordering the page.

Holdings keeps verdict badges to a short single-line label; the full verdict stays in the badge title/aria label and the row drawer, and narrow cards also print the full verdict in a visible secondary line. Money cells use the Overview rule (whole numbers at ≥1,000 or already integral, otherwise two decimals) with tabular alignment and signed P&L; the desktop table is five fixed-width columns (ticker with currency badge, status, price/market value, today's move, cumulative P&L) budgeted by ink width, with headers sharing their cells' padding and alignment so no column stretches into a dead corridor. Holdings filters are independent pills (R-64) at every width; the track never scrolls and carries no inset background. The sort trigger drops its prefix; its menu floats without reflowing the page and becomes a bottom sheet on narrow screens. The result line shows a short structural count (n/total), never an empty slot; basis notes such as USD-equivalent sorting and local-currency display stay visible or directly reachable, never only in a title; decorative explanatory sentences live in title attributes, disclosures, or the drawer instead of the first screen. Narrow views keep ticker, status, price, market value, today's move and cumulative P&L including amounts rather than deleting columns, and use one card row height. When visible copy is removed, the slot keeps a structured short value, merges into a neighbouring element, or the container is removed and the layout reflows; no empty container and no title-only meaning.

The browser contract compares the same published inputs against the parent template and stylesheet. The dashboard-guides artifact contains viewport-labelled screenshots, guide ranges, overflow, visible destinations and formatted field samples.
