# Panel review for dsh 0.3

The source references below are search keys in src/client.ts. All entries stay.
The narrow column describes the previous risk and the intended 390px behavior.
Repeated summaries serve as navigation to the full record.

| Surface and position | Source and action | Narrow layout |
|---|---|---|
| Decision Mind header and filters | DecisionMind, filter, visibleDateCount, open | Keep headline totals above dates. Wrap filters, provide full-height targets even with a mouse. |
| Daily fills and trade detail | ledger(), portfolio(), get(), list() in index.ts, .main, .qty, .pnl, .trace | Remove the date's negative offset. Retain ticker and result over tag and fill. Expand evidence vertically within the same list. |
| Sidebar and header | sidebar.panellist, conversation.session.header.utilities, balance(), taskQueue() | Keep compact availability and queue counts as entry points. Repeat the full readings in Providers and Tasks. |
| Tasks and history | WorkbenchRow, task.id, task.needs, taskTitle, waitedOf | Keep summary and wait time, open full text on click or Enter/Space. Keep arrow navigation. Align content to heading. |
| Task detail and actions | WorkbenchDetail, queueAction, workbenchAction | Wrap long identifiers in the existing scroll region. Keep action sheet, safe area and Escape. |
| Providers | WorkbenchProviderRow, balance, .wb-prov-metrics | Replace name truncation with wrapping. Let metrics take the next line when necessary. |
| Overview, stats and patrol | .wb-ov-metrics, taskStats, .tq-cov | Keep aggregate counts above history, retain existing expandable coverage rows and independently scrollable sheet. |
| Chat | chat.ts dispatch-list and dispatch-stats | Native text commands outside the browser surface. Preserve both. |

## Layout

Follow packages/client/ui-theme/src/styles/base.css for font family and theme
colors, and packages/client/ui-slots/src/client/renderer.ts for host placement.
Use the existing Workbench 20/28 heading, 14/23 row and 13/21 metadata scale.
Use 4, 8, 12, 16, 20, 24 and 32 for rhythm. Keep local high contrast gain/loss
text with signs, and use host status colors for activity. The result leads,
quantity and evidence support it, timestamps are metadata.

Local decisions: one centered column with equal outer gutters, then a 12px
inset shared by card text and date labels. The Workbench page inset owns
both row and heading edges. At phone widths allow vertical growth instead of
horizontal gestures. Reserve 44px per touch control. No view transition on
frequent switches. Keep pressed feedback and reduced motion. Compare edges
and first baselines of peers within 1 CSS pixel at 390 and 1440 in browser CI.
