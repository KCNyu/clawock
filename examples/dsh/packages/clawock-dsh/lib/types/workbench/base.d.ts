/**
 * The Workbench modules' one React boundary and class-name resolver.
 *
 * The page follows dsh's plugin rule for client UI: it renders inside the
 * host's main slot, owns no document-level styles, and resolves its classes
 * through one CSS Modules file so the loader can attach, replace and remove
 * that stylesheet with the plugin fiber. `h` is the typed `createElement`
 * alias; nothing here has side effects.
 */
import * as React from 'react';
import type { Translate } from '../copy.ts';
export type ElementProps = Record<string, unknown> | null;
export declare const h: typeof React.createElement, useEffect: typeof React.useEffect, useId: typeof React.useId, useMemo: typeof React.useMemo, useRef: typeof React.useRef, useState: typeof React.useState;
export type { Translate };
/** Class tokens declared in workbench.module.css, mapped to their hashed names. */
export declare function cx(...tokens: (string | false | null | undefined)[]): string;
/** The workbench sits on the host's own type and spacing scale; sizes are literals
 * with a comment, exactly as the host pages state them, and colours are tokens. */
export declare const WORKBENCH_WIDE = "(min-width: 1200px)";
