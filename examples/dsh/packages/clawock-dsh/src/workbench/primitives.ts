/**
 * The Workbench's controls, written the way a plugin must: markup, focus
 * behaviour and class names are copied from the host's own primitives (Button,
 * Row, Modal, tabs) instead of importing them — a plugin may not load a
 * Harness Client package as a module, and a throwing primitive would blank the
 * slot entry. Colours come from `--dsw-alias-*` tokens; sizes are the host's
 * measured page values (32/36px controls, 62px rows, 28px filter tabs).
 */
import type * as React from 'react'
import { cx, h, useEffect, useRef } from './base.ts'

export type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger'

export interface ButtonProps {
  readonly variant?: ButtonVariant
  /** Compact control height: 28px next to a field, 32px in a page header, 36px in a section. */
  readonly size?: 'sm' | 'md' | 'lg'
  /** The host's small rounded controls keep a capsule radius; rows and pages use the 8/12 ladder. */
  readonly pill?: boolean
  readonly disabled?: boolean
  readonly busy?: boolean
  readonly icon?: React.ReactNode
  readonly attrs?: Record<string, unknown>
  readonly children?: React.ReactNode
}

const BUTTON_SIZE: Record<'sm' | 'md' | 'lg', string> = { sm: 'btnSm', md: 'btnMd', lg: 'btnLg' }
const BUTTON_VARIANT: Record<ButtonVariant, string> = {
  primary: 'btnPrimary', secondary: 'btnSecondary', outline: 'btnOutline', ghost: 'btnGhost', danger: 'btnDanger',
}

/**
 * A native button with the host's variants and disabled/busy treatment.
 * @param props - variant, size, optional icon and the attributes the caller owns.
 * @returns the host-shaped control.
 */
export function Button(props: ButtonProps): React.ReactElement {
  const { attrs = {} } = props
  return h('button', {
    type: 'button',
    ...attrs,
    disabled: props.disabled === true || props.busy === true || attrs.disabled === true,
    className: cx('btn', BUTTON_SIZE[props.size ?? 'md'], BUTTON_VARIANT[props.variant ?? 'secondary'],
      props.pill !== false && 'btnPill', props.busy === true && 'btnBusy', attrs.className as string | undefined),
    'aria-busy': props.busy === true ? true : undefined,
  },
    props.icon === undefined ? null : h('span', { className: cx('btnIcon'), 'aria-hidden': 'true' }, props.icon),
    props.children === undefined ? null : h('span', { className: cx('btnLabel') }, props.children))
}

export interface IconButtonProps {
  readonly label: string
  readonly icon: React.ReactNode
  readonly attrs?: Record<string, unknown>
}

/** A 32px icon-only control: the page header's refresh, the detail's close. */
export function IconButton(props: IconButtonProps): React.ReactElement {
  const { attrs = {} } = props
  return h('button', {
    type: 'button',
    ...attrs,
    title: props.label,
    'aria-label': props.label,
    className: cx('iconBtn', attrs.className as string | undefined),
  }, h('span', { 'aria-hidden': 'true' }, props.icon))
}

/** One row of a list: a 62px button whose left text edge is the page rail + 8px. */
export function Row(props: {
  readonly selected?: boolean
  readonly attrs?: Record<string, unknown>
  readonly children?: React.ReactNode
}): React.ReactElement {
  const { attrs = {} } = props
  return h('button', {
    type: 'button',
    ...attrs,
    className: cx('row', props.selected === true && 'rowSelected', attrs.className as string | undefined),
  }, props.children)
}

/** A raised surface inside a page: the detail's summary card, a notice block. */
export function Card(props: { attrs?: Record<string, unknown>; children?: React.ReactNode }): React.ReactElement {
  const { attrs = {} } = props
  return h('div', { ...attrs, className: cx('card', attrs.className as string | undefined) }, props.children)
}

/** A compact state word with its role ink; the role also states text weight. */
export function Chip(props: {
  readonly role?: string
  readonly attrs?: Record<string, unknown>
  readonly children?: React.ReactNode
}): React.ReactElement {
  const { attrs = {} } = props
  return h('span', {
    ...attrs,
    className: cx('chip', props.role === undefined ? undefined : 'chipRole', attrs.className as string | undefined),
    'data-role': props.role,
  }, props.children)
}

/** A label/value row in the detail: 8px vertical rhythm, 13/21 label, 13/20 value. */
export interface FieldProps {
  readonly label: string
  readonly value?: React.ReactNode
  readonly sub?: React.ReactNode
  readonly control?: React.ReactNode
  readonly after?: React.ReactNode
  readonly voice?: 'warn' | 'bad'
  readonly mono?: boolean
  readonly wide?: boolean
  readonly attrs?: Record<string, unknown>
}

export function Field(props: FieldProps): React.ReactElement {
  const { attrs = {} } = props
  return h('div', {
    ...attrs,
    className: cx('field', props.wide === true && 'fieldWide', attrs.className as string | undefined),
    'data-field-voice': props.voice,
  },
    h('span', { className: cx('fieldLabel') }, props.label),
    h('span', { className: cx('fieldValue', props.mono === true && 'fieldMono') },
      props.value === undefined ? null : props.value,
      props.sub === undefined || props.sub === null ? null : h('span', { className: cx('fieldSub') }, props.sub),
      props.control === undefined || props.control === null ? null : h('span', { className: cx('fieldControl') }, props.control)),
    props.after === undefined || props.after === null ? null : h('span', { className: cx('fieldAfter') }, props.after))
}

/** A section's caption: the host's 13/20 medium label above its content. */
export function SectionHeading(props: { title: string }): React.ReactElement {
  return h('h3', { className: cx('sectionHeading') }, props.title)
}

/** A detail section: its heading, the host's 44px band, then its content. */
export function Section(props: {
  readonly title?: string | null
  readonly attrs?: Record<string, unknown>
  readonly children?: React.ReactNode
}): React.ReactElement | null {
  const { attrs = {} } = props
  if (props.title == null && (props.children === undefined || props.children === null)) return null
  return h('section', { ...attrs, className: cx('section', attrs.className as string | undefined) },
    props.title == null ? null : h('h3', { className: cx('sectionTitle') }, props.title),
    props.children)
}

/** The detail's purpose-built empty state. */
export function EmptyState(props: {
  readonly title: string
  readonly body?: string
  readonly meta?: string
  readonly action?: React.ReactNode
  readonly attrs?: Record<string, unknown>
}): React.ReactElement {
  const { attrs = {} } = props
  return h('div', { ...attrs, className: cx('empty', attrs.className as string | undefined) },
    h('div', { className: cx('emptyGlyph'), 'aria-hidden': 'true' }, props.action === undefined ? null : null),
    h('h2', { className: cx('emptyTitle') }, props.title),
    props.body === undefined ? null : h('p', { className: cx('emptyBody') }, props.body),
    props.meta === undefined ? null : h('p', { className: cx('emptyMeta') }, props.meta),
    props.action === undefined ? null : h('div', { className: cx('emptyAction') }, props.action))
}

/** One entry in the filter row; `pressed` carries the current choice. */
export function FilterTab(props: {
  readonly label: string
  readonly pressed: boolean
  readonly count?: number
  readonly attrs?: Record<string, unknown>
}): React.ReactElement {
  const { attrs = {} } = props
  return h('button', {
    type: 'button', ...attrs, role: attrs.role ?? 'button',
    className: cx('filterTab', props.pressed && 'filterTabOn', attrs.className as string | undefined),
    'aria-pressed': props.pressed,
  },
    props.label,
    props.count === undefined ? null : h('span', { className: cx('filterCount') }, props.count))
}

/** The detail's view tabs: the host detail strip (44px, 13/20, underline). */
export function DetailTab(props: {
  readonly id: string
  readonly label: string
  readonly selected: boolean
  readonly panelId: string
  readonly attrs?: Record<string, unknown>
}): React.ReactElement {
  const { attrs = {} } = props
  return h('button', {
    type: 'button', role: 'tab', id: props.id, 'aria-selected': props.selected,
    'aria-controls': props.panelId, tabIndex: props.selected ? 0 : -1, ...attrs,
    className: cx('detailTab', props.selected && 'detailTabOn', attrs.className as string | undefined),
  }, props.label)
}

/**
 * A fixed overlay with the host Modal's contract: Escape and backdrop dismiss,
 * focus moves in and never leaves, and the page behind is inert to the eye and
 * to the keyboard until it closes. It renders in place (the plugin never appends
 * to `document.body`), above the page's own stacking context.
 */
export function Sheet(props: {
  readonly title: string
  readonly closeLabel: string
  readonly onClose: () => void
  readonly children?: React.ReactNode
  readonly attrs?: Record<string, unknown>
}): React.ReactElement {
  const { attrs = {} } = props
  const panel = useRef<HTMLDivElement | null>(null)
  const close = useRef<HTMLButtonElement | null>(null)
  useEffect(() => {
    close.current?.focus({ preventScroll: true })
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const onKey = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); props.onClose(); return }
      if (event.key !== 'Tab') return
      const root = panel.current
      if (root === null) return
      const focusable = Array.from(root.querySelectorAll<HTMLElement>(
        'button:not([disabled]), a[href], input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])'))
      if (focusable.length === 0) return
      const first = focusable[0]!
      const last = focusable[focusable.length - 1]!
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
    }
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      previous?.focus({ preventScroll: true })
    }
  }, [props.onClose])
  return h('div', { className: cx('scrim'), 'data-wb-scrim': 'true' },
    h('div', {
      ...attrs,
      ref: panel,
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': props.title,
      className: cx('sheet', attrs.className as string | undefined),
      onClick: (event: { stopPropagation?: () => void }) => { event.stopPropagation?.() },
    },
      h('div', { className: cx('sheetHead') },
        h('h2', { className: cx('sheetTitle') }, props.title),
        h('button', {
          ref: close, type: 'button', className: cx('sheetClose'),
          'data-wb-sheet-back': 'true', 'aria-label': props.closeLabel, title: props.closeLabel,
          onClick: props.onClose,
        }, h('span', { 'aria-hidden': 'true' }, '✕'))),
      h('div', { className: cx('sheetBody') }, props.children)))
}
