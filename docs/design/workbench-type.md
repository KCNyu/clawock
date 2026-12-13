# Workbench type (2026-12-13)

The Workbench page states the host's measured page type literally, as
`dsh-client-ui-schedule`'s `TaskManagerPage.module.css` does. There is no
`--fs-*`/`--lh-*` ladder for this page any more: that ladder still belongs to
the Decision Mind board in `styles.module.css`, and the Workbench page no
longer reuses it.

## Closed page-type set

| Role | Size / line / weight | Where |
|---|---|---|
| Page title | 20 / 28 / 500 | `.pageTitle` |
| Row title | 14 / 23 / 500 | `.rowTitle` |
| Row meta | 13 / 21 | `.rowSub`, `.rowAge` |
| Body / intro | 13 / 20, 14 / 1.6 | `.pageIntro`, `.prose` |
| Filter and page tab | 14 / 22 | `.filterTab` |
| Detail tab | 13 / 20 | `.detailTab` |
| Detail title | 16 / 24 | `.detailTitle` |
| Section caption | 13 / 20 / 500 | `.sectionTitle` |
| Field label / value | 13 / 21, 13 / 20 | `.fieldLabel`, `.fieldValue` |
| Small print | 12 / 18 | `.fieldSub`, `.fileMeta`, `.note` |

Only 11 / 12 / 13 / 14 / 16 / 20px are allowed as font sizes in
`workbench.module.css`; line heights are 16 / 18 / 20 / 21 / 22 / 23 / 24 / 28.
The families come from `--dsw-font-family` and `--ds-font-family-code`.

State and theme selectors may change colour, never size: the browser gate and
`tests/workbench_typography.spec.js` both check that. A new role belongs in
this table and in the allowed sets together.
