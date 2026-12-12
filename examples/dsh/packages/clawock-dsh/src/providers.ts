/**
 * The provider panel's join table (2026-09-27): which balance provider pays
 * for which dispatch agent, what kind of allowance it is, and where its key
 * comes from. Declarative, no runtime imports, so the host and the client
 * bundle read the same rows.
 *
 * Adding a provider stays one row in index.ts's BALANCE_PROVIDERS (its
 * service): a provider without a row here still renders, under its own
 * label, among the paid rows (see sourceRank). A row here only adds what the
 * balance answer cannot say by itself — the agent whose queue hangs under it,
 * the plan, and its place in the order. An agent with no provider
 * (opencode's free pool) is a row with `provider: null`. The chip names
 * nothing else: every order the panel shows (the folded lines, the groups,
 * the lanes, what just ended) comes from here.
 */

export interface ProviderJoin {
  /** BALANCE_PROVIDERS id, or null for an agent no provider bills (a free pool). */
  provider: string | null
  /** The dispatch agent (agent-dispatch AGENT=) this allowance feeds, or null. */
  agent: string | null
  /** What the allowance is: 'windows' (5h + week quota), 'money' (a balance), 'pool' (free rotation, no windows). */
  kind: 'windows' | 'money' | 'pool'
  /**
   * What spending it costs: 'paid' (a subscription's windows or a balance —
   * scarce, each one its own) or 'free' (a pool of free models that stand in
   * for one another). The order's one criterion; not how capable the agent is.
   */
  tier: 'paid' | 'free'
  /** Dictionary key of the plan ("Anthropic subscription", …), the first fact of the source's group head. */
  plan: string
}

/**
 * Rows in the order the panel lists them (kcn, 2026-09-27): the paid,
 * exclusive allowances first — the two subscriptions, then the balance and
 * the token plan — and the free pool last. opencode sits low not because it
 * is weaker but because it is free and interchangeable: its models replace
 * one another inside the pool, so it is one line for the whole pool, never a
 * line per model.
 */
export const PROVIDER_JOIN: readonly ProviderJoin[] = [
  { provider: 'claude', agent: 'claude', kind: 'windows', tier: 'paid', plan: 'panel.plan.anthropic' },
  { provider: 'codex', agent: 'codex', kind: 'windows', tier: 'paid', plan: 'panel.plan.chatgpt' },
  // dsh's dispatched tasks run on DeepSeek models and are paid from this balance (#3040), so its queue hangs here.
  { provider: 'deepseek', agent: 'dsh', kind: 'money', tier: 'paid', plan: 'panel.plan.deepseek' },
  // mcode's dispatched tasks run on MiniMax models and are paid from this Token Plan, so its queue hangs here.
  { provider: 'minimax', agent: 'mcode', kind: 'windows', tier: 'paid', plan: 'panel.plan.minimax' },
  { provider: 'agy', agent: 'agy', kind: 'windows', tier: 'paid', plan: 'panel.plan.gemini' },
  { provider: null, agent: 'opencode', kind: 'pool', tier: 'free', plan: 'panel.plan.freePool' },
]

/**
 * A source's place: its row's index, times two. A provider or agent without a
 * row costs an unknown amount, so it is treated as scarce: after the known
 * paid rows, before the free ones (the odd slot between them).
 */
export function sourceRank(key: { provider?: string | null; agent?: string | null }): number {
  const at = PROVIDER_JOIN.findIndex((join) =>
    (key.provider != null && join.provider === key.provider) || (key.agent != null && join.agent === key.agent))
  if (at >= 0) return at * 2
  const free = PROVIDER_JOIN.findIndex((join) => join.tier === 'free')
  return (free < 0 ? PROVIDER_JOIN.length : free) * 2 - 1
}

/** Items that belong to an agent (tasks, slot lanes) in the panel's order; stable, so newest-first stays newest-first within an agent. */
export function byAgentRank<T extends { agent: string }>(items: readonly T[]): T[] {
  return items.map((item, at) => ({ item, at, rank: sourceRank({ agent: item.agent }) }))
    .sort((a, b) => a.rank - b.rank || a.at - b.at)
    .map(({ item }) => item)
}
