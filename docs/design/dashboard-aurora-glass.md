> **已废止（2026-12-23）** 本文仅供历史查阅。现行 Dashboard 样式以 [Dashboard CSS 规范](dashboard-css-spec.md) 为唯一依据。

# Dashboard reading surfaces

The six dashboard views share one canvas with a light `#EDF3FB` and dark
`#060B14` base and a top 120px dot-grid atmosphere band derived from the
`books.svg` house language. Focal summary blocks use borderless
**elevation-lite** (`--surface-raise`, dual-layer `--elev-1`/`--elev-2`
shadow + `--elev-inset` top sheen, and a 3px `::before` brand anchor rail)
capped at 4–6 elevated blocks on Overview. Tables remain un-elevated on the
canvas. One `clamp(38px, 3.2vw, 56px)` display figure leads the Overview
command board using tabular digits, paired with pill readouts, a gradient
area sparkline with glowing endpoint halo, and a 4-node workflow rail at
`>=1280px`.

Per-screen focal cues share one 1.5px linear icon sprite (`site/assets/icons/sprite.svg`)
and restrained GPU-only motion (`<=280ms`, zero under `prefers-reduced-motion: reduce`):
- **Overview**: elevated command board, staggered sliding-digit entrance and 220ms live-refresh count-up, spotlight hover on fine pointers, and a Dynamic-Island status capsule in the topbar.
- **Holdings**: sticky table header, inline 30-point area sparklines, and a 2px left semantic hover rail.
- **Risk**: elevation-lite hard-threshold cards with 2-cycle triggered glow, icons, and severity meters, plus reentry-radar status dots and distance bars.
- **Signals**: close-proximity label-to-value readout (`<=320px` gap at 1440px), micro delta bars, and elevated attention stat pills.
- **Plan**: three elevation-lite today stat tiles, spring disclosures, and concise caveat chips.
- **Reflect**: elevated market cards, 95% CI horizontal range bar against the 50% baseline, and a glowing endpoint halo on the native equity curve.
- **Briefs & FAQ**: monospace tabular dates, semantic status pills, spring folds, and left hover/open accent rails.

## Navigation and access

Both engines get the same base rules. Only an explicit request for reduced
transparency replaces translucent surfaces with opaque tokens. Frosted
glass (`backdrop-filter`) is limited to the topbar and floating popovers/drawers,
never content cards. Keep the header masked during scroll. The active tab has
a sliding blue lens with a solid inset edge. At 1280px and above tabs start after the brand. On
phones two 44px rows fit under 92px. The site menu opens below both rows on phones and below its
trigger on wide screens without moving the tabs or overlapping the hero total P&L
figure. A transparent outside-click target dismisses it without dimming any
page. The popover stays right-aligned with its trigger across Dashboard,
Briefs, and FAQ. Escape restores focus to the trigger.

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
The dashboard-guides artifact covers menu geometry, keyboard dismissal,
elevation-lite bounds, display hero sizing, and Signals label-to-value
proximity. The contrast, component language, CSS token and motion tests check
palette, focus, typography and reduced motion. Revert the merge commit to
roll back.
