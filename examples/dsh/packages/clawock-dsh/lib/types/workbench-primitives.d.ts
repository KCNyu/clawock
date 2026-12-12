/**
 * Workbench primitives — the only place a Workbench page may name a visual
 * class. Each primitive has one value set in `styles.module.css` (the token
 * block at the bottom of the sheet), so the queue, the task detail, History
 * and the brief sheet cannot drift apart again.
 *
 * The legacy class tokens (`wb-row`, `wb-group`, `tq-d-*`, …) are kept: the
 * geometry and plugin specs address them, and renaming would turn a design
 * contract into a test rewrite. A primitive owns the mapping instead, so a
 * page composes a role, not a class.
 *
 * Plain `createElement`, matching `client.ts`: the loader supplies React at
 * runtime and the bundle must stay free of JSX transforms.
 */
import * as React from 'react';
/** A DOM attribute bag a page passes through; the primitive owns the class. */
export type Attrs = Record<string, unknown>;
export declare function cx(...tokens: (string | false | null | undefined)[]): string;
/** One row: the queue and History share this exact height, padding and type. */
export declare function Row(props: {
    variant?: 'queue' | 'history';
    selected?: boolean;
    attrs?: Attrs;
    children?: React.ReactNode;
}): React.ReactElement;
/** A disclosure or a navigation header: one 44px host row, one chevron. */
export declare function SectionHeader(props: {
    title: React.ReactNode;
    summary?: React.ReactNode;
    lead?: React.ReactNode;
    chevron?: React.ReactNode;
    tone?: 'danger' | 'neutral';
    attrs?: Attrs;
}): React.ReactElement;
/** A static section label; a header you can press is `SectionHeader`. */
export declare function SectionHeading(props: {
    title: React.ReactNode;
}): React.ReactElement;
/** One control: the host's 36px md button; `pill` is the 28px sm control. */
export declare function Button(props: {
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
    pill?: boolean;
    plain?: boolean;
    attrs?: Attrs;
    children?: React.ReactNode;
}): React.ReactElement;
/** One status/count chip. */
export declare function Chip(props: {
    attrs?: Attrs;
    children?: React.ReactNode;
}): React.ReactElement;
/** One raised reading surface (a card is the page's only bordered block). */
export declare function Card(props: {
    attrs?: Attrs;
    children?: React.ReactNode;
}): React.ReactElement;
/** The one overlay: host modal mask, card, a 56px head with a 28px close control. */
export declare function Sheet(props: {
    title: React.ReactNode;
    closeLabel: string;
    onClose: () => void;
    attrs?: Attrs;
    children?: React.ReactNode;
}): React.ReactElement;
/** One label/value line (definition list semantics, even when visually a row). */
export declare function Field(props: {
    label: React.ReactNode;
    value: React.ReactNode;
    sub?: React.ReactNode;
    control?: React.ReactNode[];
    after?: React.ReactNode;
    wide?: boolean;
    mono?: boolean;
    voice?: 'warn' | 'bad';
    attrs?: Attrs;
}): React.ReactElement;
/** One empty surface: title, optional body/meta, one action. */
export declare function EmptyState(props: {
    title?: React.ReactNode;
    body?: React.ReactNode;
    meta?: React.ReactNode;
    glyph?: React.ReactNode;
    action?: React.ReactNode;
    attrs?: Attrs;
}): React.ReactElement;
/** A two-line detail title with a keyboard/touch disclosure for the full name.
 * Keep the heading itself (and its focus ref) stable; only add a sibling action
 * when actual rendered geometry overflows, including after a pane resize.
 */
export declare function DetailTitle(props: {
    text: string;
    moreLabel: string;
    lessLabel: string;
    titleRef?: React.Ref<HTMLElement>;
}): React.ReactElement;
