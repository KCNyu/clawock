# Dashboard — Aurora Glass

This is the current dashboard visual system (`site/assets/css/dashboard.css`,
`site/index.html`, `site/_layouts/default.html`). It supersedes the blue-grey
"glass controls" pass; the historical notes under `docs/design/` remain as
decision records only.

## Direction

- **One luminous field, opaque reading sheets.** A pale-sky canvas in light mode
  and deep midnight ink in dark mode carry a static aurora (no drifting blobs).
  Content cards are opaque porcelain/ink sheets with a soft top sheen and a
  layered shadow, so numbers stay readable while the page keeps depth.
- **Glass belongs to chrome.** Real `backdrop-filter` is restricted to the sticky
  topbar, the site-menu popover, the decision-map drawer and the equity tooltip.
  Tabs, segmented controls and chips use a zero-cost glass recipe: blue-tinted
  translucent fill, 1px specular rim, soft top highlight and contact shadow.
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
  phones). Desktop detail views stack full-width sheets; Overview uses its
  two-column ledger flow.

## Navigation and the site menu

- Wide screens (≥1280px) share one 65px glass bar: brand left, centred view
  switcher, site-menu trigger and refresh right. 1024–1279px puts the view
  switcher on a second row; phones use a scrollable glass capsule track and keep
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
