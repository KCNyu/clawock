# Interactive tool routes

Ordinary chat needs only current context. Read the book for a position or portfolio question. Use live quotes and FX under the data rules in `AGENTS.md`.

| Request | Route |
| --- | --- |
| One US or HK stock | `us-stock-analysis` or `hk-stock-analysis`. Use the analysis mode suited to the question. |
| Holdings, exposures or risk | `portfolio-risk-review`. Use `portfolio-swarm-review` when asked for a complete review or before a proposed large adjustment. |
| Risk follow-ups | `clawock risk followups --leg HK\|US --json`. Confirm the ID before explicit `ack`, `override` or `reassess`. An override needs a reason and a 1–168 hour TTL. Complete reassessment with the reviewed result. |
| A new name or an earnings event | Use `entry-gate` or `earnings-review`. Retain the artifacts and cite the filing. Use `clawock discover-stocks --json` for idea generation and `clawock thesis`, `provenance`, and `research` for the research record. |
| Semiconductor chokepoint or thesis stress test | `serenity-skill` on request. Treat social and KOL commentary as weak evidence. |
| Live news or JS-heavy source | `clawock web-search` with the research bucket and relevant providers. Use the browser only if the session exposes it. See the provider quotas and fetch rules in `docs/reference/data-coverage.md`. |
| Coding task or an existing work item | A named Claude Code, Codex, OpenCode, or dsh request uses the host dispatch skill. Forward the request and known context. A direct or no-delegation request stays here. Use the task history command for prior work and `gh --repo owner/repo` outside that checkout. |
| Prior engineering context | In direct chat use `memory_search` with `corpus=all`, then `memory_get` for the relevant shared topic. Give conclusions in the private reply and keep raw topic text out of market products. |
| Frozen OpenClaw operations | Follow the fork build and install runbook. |

For example, a portfolio risk question goes to `portfolio-risk-review`. A question about what MACD means can be answered directly. A quote request with an unavailable provider should name the failed source and continue through the documented fallback.

Use `clawock entry-gate` before opening exposure to a new name. Use
`gray_needs_evidence` when the evidence is thin and record the gap. The
entry-gate hard vetoes apply before scoring. Use `clawock earnings` for earnings
quality and `clawock thesis` for thesis state. Record provenance with
`clawock provenance` and use `clawock research` for the research surface.
Their artifacts live in `memory/entry-gates/`, `memory/earnings/` and
`memory/theses/`. Follow the [research cadence](../operations/research-cadence.md).

For host maintenance use `openclaw-tune` for health and disk investigations.
Use `openclaw-upgrade` when working on the frozen build and verify the schedule
and installed identity afterward. For JavaScript-rendered sources use
`scrapling` when available. The `tavily-search` directory documents the
Tavily provider's quota and research entry point.
