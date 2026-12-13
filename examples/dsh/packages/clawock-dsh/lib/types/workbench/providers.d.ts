/**
 * The Providers segment: one row per subscription or paid account, on the same
 * row grammar as the task list. A row states the provider, its readable
 * balance/quota, the reset that matters, and a 3px share bar; the pin control
 * orders the reader's own first row. No card, no second table.
 */
import type * as React from 'react';
import { type Translate } from './base.ts';
import type { BalanceRow, ProviderRowView } from '../panel.ts';
/** The Providers page: rows, or the one empty/error state that explains itself. */
export declare function ProvidersView(props: {
    rows: ProviderRowView[];
    t: Translate;
    now: number;
    detailOf: (provider: string) => BalanceRow | undefined;
    loading: boolean;
    error: string | null;
    pinned: string | null;
    onPin: (key: string) => void;
}): React.ReactElement;
