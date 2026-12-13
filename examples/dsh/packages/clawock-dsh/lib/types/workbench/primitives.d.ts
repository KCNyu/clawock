/**
 * The Workbench's controls, written the way a plugin must: markup, focus
 * behaviour and class names are copied from the host's own primitives (Button,
 * Row, Modal, tabs) instead of importing them — a plugin may not load a
 * Harness Client package as a module, and a throwing primitive would blank the
 * slot entry. Colours come from `--dsw-alias-*` tokens; sizes are the host's
 * measured page values (32/36px controls, 62px rows, 28px filter tabs).
 */
import type * as React from 'react';
export type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
export interface ButtonProps {
    readonly variant?: ButtonVariant;
    /** Compact control height: 28px next to a field, 32px in a page header, 36px in a section. */
    readonly size?: 'sm' | 'md' | 'lg';
    /** The host's small rounded controls keep a capsule radius; rows and pages use the 8/12 ladder. */
    readonly pill?: boolean;
    readonly disabled?: boolean;
    readonly busy?: boolean;
    readonly icon?: React.ReactNode;
    readonly attrs?: Record<string, unknown>;
    readonly children?: React.ReactNode;
}
/**
 * A native button with the host's variants and disabled/busy treatment.
 * @param props - variant, size, optional icon and the attributes the caller owns.
 * @returns the host-shaped control.
 */
export declare function Button(props: ButtonProps): React.ReactElement;
export interface IconButtonProps {
    readonly label: string;
    readonly icon: React.ReactNode;
    readonly attrs?: Record<string, unknown>;
}
/** A 32px icon-only control: the page header's refresh, the detail's close. */
export declare function IconButton(props: IconButtonProps): React.ReactElement;
/** One row of a list: a 62px button whose left text edge is the page rail + 8px. */
export declare function Row(props: {
    readonly selected?: boolean;
    readonly attrs?: Record<string, unknown>;
    readonly children?: React.ReactNode;
}): React.ReactElement;
/** A raised surface inside a page: the detail's summary card, a notice block. */
export declare function Card(props: {
    attrs?: Record<string, unknown>;
    children?: React.ReactNode;
}): React.ReactElement;
/** A compact state word with its role ink; the role also states text weight. */
export declare function Chip(props: {
    readonly role?: string;
    readonly attrs?: Record<string, unknown>;
    readonly children?: React.ReactNode;
}): React.ReactElement;
/** A label/value row in the detail: 8px vertical rhythm, 13/21 label, 13/20 value. */
export interface FieldProps {
    readonly label: string;
    readonly value?: React.ReactNode;
    readonly sub?: React.ReactNode;
    readonly control?: React.ReactNode;
    readonly after?: React.ReactNode;
    readonly voice?: 'warn' | 'bad';
    readonly mono?: boolean;
    readonly wide?: boolean;
    readonly attrs?: Record<string, unknown>;
}
export declare function Field(props: FieldProps): React.ReactElement;
/** A section's caption: the host's 13/20 medium label above its content. */
export declare function SectionHeading(props: {
    title: string;
}): React.ReactElement;
/** A detail section: its heading, the host's 44px band, then its content. */
export declare function Section(props: {
    readonly title?: string | null;
    readonly attrs?: Record<string, unknown>;
    readonly children?: React.ReactNode;
}): React.ReactElement | null;
/** The detail's purpose-built empty state. */
export declare function EmptyState(props: {
    readonly title: string;
    readonly body?: string;
    readonly meta?: string;
    readonly action?: React.ReactNode;
    readonly attrs?: Record<string, unknown>;
}): React.ReactElement;
/** One entry in the filter row; `pressed` carries the current choice. */
export declare function FilterTab(props: {
    readonly label: string;
    readonly pressed: boolean;
    readonly count?: number;
    readonly attrs?: Record<string, unknown>;
}): React.ReactElement;
/** The detail's view tabs: the host detail strip (44px, 13/20, underline). */
export declare function DetailTab(props: {
    readonly id: string;
    readonly label: string;
    readonly selected: boolean;
    readonly panelId: string;
    readonly attrs?: Record<string, unknown>;
}): React.ReactElement;
/**
 * A fixed overlay with the host Modal's contract: Escape and backdrop dismiss,
 * focus moves in and never leaves, and the page behind is inert to the eye and
 * to the keyboard until it closes. It renders in place (the plugin never appends
 * to `document.body`), above the page's own stacking context.
 */
export declare function Sheet(props: {
    readonly title: string;
    readonly closeLabel: string;
    readonly onClose: () => void;
    readonly children?: React.ReactNode;
    readonly attrs?: Record<string, unknown>;
}): React.ReactElement;
