# Workbench host conformance (2026-12-13)

kcn's review: "现在这个 workbench 设计的太臃肿杂乱了，你按照 dsh plugin 实践最
佳规范参考 automation tasks 的插件一样重构一下吧".

This pass does not add more measured value tables on top of the old design
system. It removes the design system: the Workbench page is now one module
tree on the host's own page grammar, the way the Automation tasks plugin
(`dsh-client-ui-schedule`) is built.

## What changed

| Before | After |
|---|---|
| `src/client.ts` (4,352 lines) held the Decision Mind tab, the balance chip, the panellist icon and the whole Workbench page | the Workbench lives in `src/workbench/`: `page.ts` (shell + list), `detail.ts` (task detail), `providers.ts`, `overview.ts` (Patrol/Stats/History), `icon.ts` (panellist + trailing alert), `shared.ts` (glyphs/chips/fields), `data.ts` (queue/balance/stats channels), `primitives.ts` (host-shaped controls), `injection.ts` (the registration faces), `base.ts` |
| a `--wb-*` token block, a private `--fs/--lh` type ladder and a primitives module restating every control's height, padding and type | one page CSS module that names `--dsw-alias-*` tokens and states the host's measured values literally, exactly as `TaskManagerPage.module.css` does |
| Tasks/Providers/Overview segments plus accordions, "按状态/按来源", capped group folds and a stored fold map | a three-way page switcher, one status filter row (all / pending / running), one flat task list and a right detail pane; no folds and no group-by state |
| brief/log/timeline were overlay sheets with their own scrim, focus trap and close control | they are the detail's view tabs (summary / brief / log / progress), on the host detail's 44px tab strip; the model picker is the one dialog left |
| the panellist icon wrote `Workbench · 1 alert` into the host button from an effect (label, title, rail attribute) | the icon is decorative; the count is registered on `sidebar.panellist.trailing`, whose text the host already treats as part of the row's accessible name |

The page keeps every data channel and every write the old page had: queue and
provider polling, task actions (`cancel`, `retry`, `wrapup`, `ack`, priority,
budgets, model), brief/log/timeline reads, full-file exits, the provider pin,
Patrol/Stats/History, and the toast. Approvals stay in the conversation; the
Continue/Modify/Stop presets removed in #4272 stay removed (the refactor must
not resurrect a button the host half no longer serves).

## Host page grammar (measured reference)

| Host element | Measured value | Workbench element |
|---|---|---|
| Page content | 960px column, `0 clamp(24px,4vw,48px) 48px`, 28px top | `.pageContent` |
| Page heading | h1 20px / 28px / 500 | `.pageTitle` |
| Filter tabs | 28px, padding 0 10px, radius 14px, 14/22, selected on `--dsw-alias-interactive-bg-hover` | page switcher and status filter share `.filterTab` |
| List row | 62px, 8px inset, 12px gap, radius 12, title 14/23/500, meta 13/21 | `.row` |
| Controls | header 32px, section 36px, field 28px, radius 8 (pill controls 999) | `.btnMd` / `.btnLg` / `.btnSm` |
| Detail pane | `.5px` left rule, 24px gutter, 14/1.6 body | `.detailPane`, `.detailScroll` |
| Detail tabs | 44px strip, 13/20 labels, 2px underline for the active view | `.detailTabsBar` |
| Modal | Escape/backdrop dismiss, focus moves in and is trapped, app-level scrim | `primitives.Sheet` |

## Remaining differences

1. Providers is a data table (name, balance/quota, reset and a 3px bar) with no
   direct host analogue; it uses the same row rhythm and tokens.
2. Patrol, Stats and History still render through the established `.pbc/.tq`
   sheet (the old detail surfaces). The page shell and their entry rows are on
   the host grammar; converting their bodies is a separate change. The
   workbench module no longer carries the old `--wb-*` token layer.
3. The task list has no search field: the Workbench has no search data flow,
   and the refactor does not invent a feature.

## Verification

```bash
cd examples/dsh/packages/clawock-dsh && node build.mjs
node tests/workbench_tokens.spec.js
node tests/workbench_typography.spec.js
node tests/workbench_fsm.spec.js
node tests/decision_studio_plugin.spec.js
NODE_PATH=<playwright> node tests/workbench_overlap.spec.js   # browser gate
```

The browser gate keeps one generic intersection scan (with a deliberate
negative control), the measured geometry above, the row's pixel diff against
the measured Automation row, and a sidebar check that the trailing alert stays
inside the host row.

## Related

- [`workbench-type.md`](workbench-type.md)
- [`workbench-geometry.md`](workbench-geometry.md)
