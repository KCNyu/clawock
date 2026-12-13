# Panel review for dsh 0.3

The source references below are search keys in src/client.ts. All entries stay.
The narrow column describes the previous risk and the intended 390px behavior.
Repeated summaries serve as navigation to the full record.

| Surface and position | Source and action | Narrow layout |
|---|---|---|
| Decision Mind header and filters | DecisionMind, filter, visibleDateCount, open | Keep headline totals above dates. Wrap filters, provide full-height targets even with a mouse. |
| Daily fills and trade detail | ledger(), portfolio(), get(), list() in index.ts, .main, .qty, .pnl, .trace | Remove the date's negative offset. Retain ticker and result over tag and fill. Expand evidence vertically within the same list. |
| Sidebar and header | sidebar.panellist, conversation.session.header.utilities, balance(), taskQueue() | Keep compact availability and queue counts as entry points. Repeat the full readings in Providers and Tasks. |
| Tasks and history | workbench/page.ts, task.id, task.needs, taskTitle, waitedOf | One flat list under a status filter (all / pending / running); a row opens the detail (phone) or selects it in the right pane (desktop). No folds, no group-by. |
| Task detail and actions | workbench/detail.ts, queueAction | The detail is one pane with a 44px view-tab strip (summary / brief / log / progress) and one 24px scroller; the model picker is the only dialog. Keep the safe area and Escape. Approvals are conversation-native: the page writes no acknowledgement and carries no continue/modify/stop preset; a bare NEEDS `none` is not printed as row context. |
| Providers | WorkbenchProviderRow, balance, .wb-prov-metrics | Replace name truncation with wrapping. Let metrics take the next line when necessary. |
| Overview, stats and patrol | workbench/overview.ts, taskStats, .tq-cov | Overview is three host rows (Patrol / Stats / History); each opens a page with a back crumb, and the bodies keep the existing `.pbc/.tq` sheet. |
| Chat | chat.ts dispatch-list and dispatch-stats | Native text commands outside the browser surface. Preserve both. |

## Layout

The Workbench is a native host main panel, not its own design system:

- One centred column capped at 960px with the host entry-page insets
  (20px on phones, 32/40/48px at 768/1024/1280 and wider), a 20/28 page
  title, a 13/20 intro and 16/24 dialog titles.
- Controls are the host's 36px md button, 28px sm button, 28px icon button
  and 44px section row; type roles are the host's 14/23 row, 14/22 body,
  13/20 UI, 13/21 meta, 12/18 small and 11/16 tag steps.
- Rows are the measured Automation-tasks row: 8px inset, 2px title/meta gap,
  hover and press surfaces, hairline list rules.
- Tasks is a 320px queue column beside one detail column at >=1200px; below
  that the same content is a list -> detail page, one mounted at a time.
- Sheets are the host modal (centred, panel radius, prominent elevation,
  mask) and NEVER a bottom-docked custom panel. Empty, loading and failure
  states are centred host copy.
- At phone widths allow vertical growth instead of horizontal gestures;
  navigation rows and tabs take 44px, and the scroll body reserves the
  72px host/safe-area bottom. Keep pressed feedback and reduced motion.

Compare edges and first baselines of peers within 1 CSS pixel at 390, 768
and 1440 in browser CI. The token, type-table and overlap specs enforce the
values above.
