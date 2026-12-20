# Dashboard reading surfaces

The six dashboard views share one canvas with one static tint. The light
background is #EDF3FB and the dark background is #060B14. Sections use spacing,
17px headings and 14px subheads. One 34px figure leads each summary. Figures
use tabular digits. The return summary keeps trading-day statistics in a
disclosure. The exposure bar shows the US share of the combined USD book.

## Navigation and access

Both engines get the same base rules. Only an explicit request for reduced
transparency replaces translucent surfaces with opaque tokens. Keep the header
masked during scroll. The active tab has a solid 2px underline. At 1280px and
above tabs start after the brand. On phones two 44px rows fit under 92px.
The site menu opens directly below its top-right trigger without moving the
tabs or overlapping the hero total P&L figure. A transparent outside-click
target dismisses it without dimming any page. The popover stays right-aligned
with its trigger across Dashboard, Briefs, and FAQ. Escape restores focus to
the trigger.

Holdings show six columns on desktop and three on phones. Activate a row to
inspect costs, quantity, session and evidence. Additional sort keys use the
same header handlers. At 600px and below the heat grid shows the latest five
available returns while the cumulative value and sparkline keep their original
eight-observation window. The generated time is displayed in Hong Kong time.

## Verification and rollback

Run the CI dashboard-engines job with the published data fixture. It uses
node tests/dashboard_engines.cjs and records six widths, both themes and
Chromium and WebKit in the dashboard-engines artifact. Pull requests include
parent and candidate screenshots using one data generation. Compare the
initial, scrolled and heat views with the associated metrics.json.
The dashboard-guides artifact covers menu geometry and keyboard dismissal.
The contrast, component language, CSS token and motion tests check palette,
focus, typography and reduced motion. Revert the merge commit to roll back.
