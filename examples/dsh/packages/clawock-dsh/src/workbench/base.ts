/**
 * The Workbench modules' one React boundary and class-name resolver.
 *
 * The page follows dsh's plugin rule for client UI: it renders inside the
 * host's main slot, owns no document-level styles, and resolves its classes
 * through one CSS Modules file so the loader can attach, replace and remove
 * that stylesheet with the plugin fiber. `h` is the typed `createElement`
 * alias; nothing here has side effects.
 */
import * as React from 'react'
import styles from './workbench.module.css'
import type { Translate } from '../copy.ts'

export type ElementProps = Record<string, unknown> | null

export const { createElement: h, useEffect, useId, useMemo, useRef, useState } = React

export type { Translate }

/** Class tokens declared in workbench.module.css, mapped to their hashed names. */
export function cx(...tokens: (string | false | null | undefined)[]): string {
  const out: string[] = []
  for (const token of tokens) {
    if (token === '' || token === false || token === null || token === undefined) continue
    // A token with no rule renders verbatim (unhashed) instead of vanishing, so
    // a stale class name stays visible in the DOM and in the specs that walk it.
    out.push(styles[token] ?? token)
  }
  return out.join(' ')
}

/** The workbench sits on the host's own type and spacing scale; sizes are literals
 * with a comment, exactly as the host pages state them, and colours are tokens. */
export const WORKBENCH_WIDE = '(min-width: 1200px)'
