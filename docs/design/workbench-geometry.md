# Workbench geometry (2026-12-13)

The Workbench is one host page: a 960px content column, a flat task list and a
right detail pane. This file records the geometry the browser gate pins.

## Rails (phone, 390px)

| Landmark | Position |
|---|---|
| Page title / intro / page switcher / status filter | left 20px |
| List row box | left 20px; row text 28px (the row's own 8px inset) |
| Detail tab strip / title / fields | 20px gutter on a phone, 24px in the desktop pane |

## Rows and controls

| Element | Height / rhythm |
|---|---|
| Task row | 62px min, 8px padding, 12px gap, 12px radius, 2px list gap |
| Page switcher / status filter | 28px, padding 0 10px, radius 14px |
| Page controls | 32px; section actions 36px; field controls 28px |
| Detail tab strip | 44px, 2px active underline, 36px tab gap |
| Detail scroller | 24px gutter (20px phone), 32px bottom |
| Provider row | 10px vertical padding, 2px inner gap, 3px share bar inset 24px |
| Empty state | 48px / 20px padding, 44px action |

The `workbench-overlap` job runs these at 320 / 375 / 390 / 1440, in light and
dark themes, for the list, detail, providers and overview surfaces, plus a
negative control that injects a 12px row overlap and must fail the same scan.
