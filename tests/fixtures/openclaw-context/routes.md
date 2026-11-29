# Example routes

- Market analysis uses `hk-stock-analysis` and `us-stock-analysis`.
- Portfolio work uses `portfolio-risk-review` and `portfolio-swarm-review`.
- Scheduled market analysis uses `daily-deep-brief`.
- Research uses `entry-gate`, `earnings-review` and `serenity-skill`.
- Research entry points are `clawock entry-gate`, `clawock earnings`, `clawock thesis`,
  `clawock provenance` and `clawock research`. Record `gray_needs_evidence` when
  evidence is missing, and apply the hard vetoes before scoring.
- The workspace holds `memory/entry-gates/`, `memory/earnings/` and `memory/theses/`.
  See `docs/operations/research-cadence.md` for the schedule.
- Maintenance uses `openclaw-tune` and `openclaw-upgrade`.
- Optional sources use `scrapling` and `tavily-search`.
- Shared procedure fragments live under `skills/_shared/`.
