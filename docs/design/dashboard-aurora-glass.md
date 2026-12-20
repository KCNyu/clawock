# Dashboard — Aurora Glass

This is the current dashboard visual system (`site/assets/css/dashboard.css`,
`site/index.html`, `site/_layouts/default.html`). It supersedes the blue-grey
"glass controls" pass; the historical notes under `docs/design/` remain as
decision records only.

## Direction

- **One continuous reading surface.** A pale-sky canvas in light mode
  and deep midnight ink in dark mode carry a static aurora (no drifting blobs).
  Dashboard sections share this canvas. Transparent edges preserve alignment.
  Spacing groups 14px headings and quieter subheads. Transparent carousel
  slides travel side by side. Floating menus retain an independent surface.
  Only the desktop header blurs scrolling text. The tab rail has no painted track.
  A moving beam and stronger type identify the selected view.
- **Glass belongs to chrome.** Real `backdrop-filter` is restricted to the sticky
  topbar, the site-menu popover, the decision-map drawer and the equity tooltip.
  Segmented controls use an unpainted track with a 6% blue wash on the
  selected value. Focus rings and the solid reduced-transparency fallback remain.
- **Colour carries meaning.** Cobalt is the interaction/brand and US hue, violet
  marks Hong Kong, mint is positive, rose is negative and amber is caution.
  Every hue has a separate `*-ink` step for text on tinted surfaces. Dark mode
  pairs a near-black blue canvas (`#050a12`) with deep navy sheets and crisp
  near-white ink; light mode pairs sky-blue canvas (`#ecf4fd`) with white sheets
  and deep navy ink. No large areas share one flat blue-grey tone.
- **Typography.** Eight size tokens (`--fs-display` 34–58px through
  `--fs-micro` 11px). Large numbers use the sans stack with tabular lining
  figures and tight tracking; mono is limited to identifiers, dates and compact
  numeric table cells, never CJK prose. No uppercase transforms.
- **Geometry.** 24px sheets, 16px floating layers, 12px controls/insets, 8px
  small chips; 4/8/12/16/24/32 spacing steps; 28/32px page gutter (16px on
  phones). Desktop detail views stack full-width sections; Overview uses its
  two-column ledger flow.

## Navigation and the site menu

- Wide screens (≥1280px) share one 65px glass bar: brand left, centred view
  switcher, site-menu trigger and refresh right. 1024–1279px puts the view
  switcher on a second row; phones use an unpainted row and keep
  all six tabs visible at 320px.
- The site menu is an **overlay popover**, never an in-flow disclosure. It is
  absolutely positioned below the bar (below the view strip on compact
  dashboard widths), right-aligned to its trigger, and never changes the height
  of the topbar, the tabs, or the content below it. A scrim dims the page
  beneath the sticky bar, clicking it or pressing Escape closes the menu, and
  Escape returns focus to the trigger. The four destinations carry inline icons,
  the current item carries a check and `aria-current="page"`, and every item is
  at least 44px tall. The same markup and behaviour ship on Jekyll reading pages
  through `_layouts/default.html`.
- Refresh remains an unboxed glyph with a 44px invisible hit area.

## Verification contract

- `tests/test_dashboard_contrast.py`, `test_dashboard_css_tokens.py` and
  `test_dashboard_component_language.py` cover the palette ladder, tinted-chip
  AA contrast, lens translucency, motion tokens and frosted-surface fallbacks.
- `tests/dashboard_tab_runtime.spec.js::testDashboardGuides` captures all six
  views plus the open menu in both themes at 390/1440 and asserts the menu
  overlay leaves topbar/tabs/main/panel geometry unchanged and shows a painted
  scrim. `site_layout_mobile.spec.js` covers the reading-page header.
- `tests/dashboard_tab_runtime.spec.js::testHoldingsAndHeroNeverTruncate`,
  `testCardRhythmIsOneScalePerTier`, `testEveryControlAnswersAPress`,
  `testEveryPhoneControlIsAFingerTarget` and `testNoBlockIsPaintedTheColourOfWhatItSitsOn`
  keep geometry, touch targets and surface separation in check.

## Rollback

Changes live in `site/` and the dashboard browser contract; revert the merge
commit to return to the previous design. Re-run the browser guide capture after
any rollback.


## Component motion & detail polish

A second pass (2026-12-20) refined buttons, the site-menu dropdown, view tabs,
cards and status chips using patterns popularized by lightweight component
galleries, implemented natively (CSS plus a few lines of vanilla JS — no
external runtime, font or CSS bundle):

- **React Bits (Glare Hover / shiny buttons) & Cult UI (Halo controls)**:
  glass controls get a specular inner highlight (`--spec-wash`), a soft
  `--btn-glow` halo on hover, a one-pixel hover lift via the `translate`
  property (so the global `:active` press scale remains the sole `transform`
  owner), and a springy focus/press response.
- **Aceternity UI**: confine the highlight to interactive targets. Reading
  sections have no pointer listener or hover illumination.
- **Motion Primitives (Animated Background / tabs, dropdowns)**: a spring-
  eased accent beam (`.tab-lens`) sits under the active tab and glides between
  tabs at every width; the menu panel enters with a short opacity/clip reveal and its items
  fade in on a 30–105 ms stagger (opacity/clip only, so geometry never
  shifts while the popover settles); disclosure chevrons rotate on the spring
  curve.
- **Animate UI (disclosures / icons)**: folds and expanders share a transparent
  resting state with a centered full-width more-toggle; menu icons use a clean
  NeatIcons-style 1.6px outline set (15px) with explicit `width`/`height` and
  `fill`/`stroke` attributes so a stale or missing stylesheet can never turn
  them into oversized filled glyphs.
- **Typography, copy and layout checks** (godly.website / Wonderlist /
  cta.gallery / motionin.design references): the dashboard brand mark floats in a
  30px slot; the trigger uses a
  crisp SVG chevron and a compact painted face inside a 44px touch target; on
  phones the six view tabs become equal-width cells in an unpainted rail with
  the sliding beam; the site-menu popover is a compact 188×188px sheet with no
  in-panel heading (44px touch rows, 36px painted faces). Body copy and button
  labels stay short and verb-led ("去风险页", "展开全文", "更早的 N 条").
- **Chart tooltips** use `--font`, 12px radius, layered `--shade-4`/`--shade-2`
  shadows and `confine: true` so they stay inside the plot on phones.
- **Safari bottom-bar clearance**: compact viewports add
  `max(96px, 64px + env(safe-area-inset-bottom))` bottom padding and scroll
  padding to every panel, so the last KPI row and footer can always scroll
  above the iOS Safari toolbar and home indicator.

All of this motion is transform/opacity only, lives inside the global
reduced-motion switch. The static and browser gates for hover twins, press scale,
corner scale, tint scale, contrast and no-layout-shift menu geometry continue
to cover the new rules.


## Compact ledger

At 900px and below, keep the five visible sort keys in a toolbar above
two lines per instrument. The first aligns ticker, status and price. The
second aligns value, session performance and total P&L. Evidence expands
to the same width. At wider sizes only a horizontally scrolled ledger needs
an opaque frozen column. Test both themes with evidence open and after sort.
