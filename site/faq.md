---
layout: default
title: FAQ — Agent-Native Investment Decision Workflows
lang: en
locale: en_US
description: Answers to the questions new users ask about clawock — an open-source, agent-native investment decision workflow with a public code-graded scorecard on a real HK + US account.
---

# FAQ

[Browse the weekly reviews and English summaries](https://kcnyu.github.io/clawock/briefs.html#weekly-reviews).

## What is clawock?

clawock is an open-source, **agent-native investment decision-workflow engine**
with a verifiable harness. It is not a trading bot and not a copy-trading
service: an external agent runtime (Claude Code, Codex, OpenClaw, DeepSeek
Harness, Antigravity, or your own) owns the model and tools, while clawock owns the decision
contract — certified evidence, a mandatory opposing case, deterministic money
and FX reconciliation, and a public scorecard.

A real Hong Kong + US brokerage account has run it from launch. Every judgment
is settled by Python and published, losses included.

## Is this an AI trading bot that makes money?

No. The [dashboard data](https://kcnyu.github.io/clawock/assets/data/dashboard.json)
shows the account owner's combined return under `net_principal_return.combined_usd`.
The [policy simulation](https://kcnyu.github.io/clawock/assets/data/shadow_portfolio.json)
compares triggered recommendations with buy-and-hold, including trades the owner
skipped. Check `as_of`, costs and `net_cumulative_diff` for each currency.
A positive simulation result alone cannot establish a live trading edge.

## Why use it without a proven trading edge?

Three things it delivers today:

1. A daily 08:03 brief with a chain of evidence, delivered to WeChat and Telegram;
2. An audit framework where every decision can be recomputed and checked
   (`clawock audit-resettle`, `clawock reconcile`, `clawock integrity`);
3. An honest baseline — any future strategy or agent can be compared against
   the live, publicly settled record.

## How is the scorecard different from other AI trading projects?

- **The model can't grade itself.** LLMs propose trades; Python settles them
  from canonical vendor bars on each market's own calendar.
- **No cherry-picking.** The raw ledger (`memory/decisions.jsonl`) is public.
- **One thesis counts once.** Repeated restatements collapse into one episode,
  so holding a position for five mornings doesn't manufacture five samples.
- **Human-in-the-loop is disclosed.** Follow-through decisions belong to the
  account owner; every followed/not-followed entry carries a source. Until the
  follow-rule set is published for audit, account return is labeled
  human-in-the-loop performance, not model performance.

## Which agent frameworks does it work with?

Any harness that can read a file and write `decision.json`: Claude Code,
Codex, OpenClaw, DeepSeek Harness, Antigravity, or a plain CLI. The contract is
files and a CLI — swap harnesses and the workflow does not move. See
[examples](https://github.com/KCNyu/clawock/tree/master/examples)
for the same run driven from six harnesses.

## Does it work with DeepSeek Harness?

Yes. A plugin and skill package is published on npm as `clawock-dsh`; install
the plugin with `dsh plugin --profile web add clawock-dsh`, then copy its
bundled `investment-decision` skill into `~/.dsh/skills/` (required on rc.6+)
and restart the web profile. The agent then follows the same prepare →
`decision.json` → publish loop, with the model call staying entirely in your
runtime.

## How do I install it?

```bash
python -m pip install clawock
clawock workflow install investment-decision --workspace ./my-decision
clawock init ./my-decision --workflow investment-decision
cd ./my-decision && mkdir -p .clawock/work
clawock run prepare > .clawock/work/request.json
# your agent reads the installed skill and request.json, then writes decision.json
clawock run publish --request .clawock/work/request.json --artifact decision.json=decision.json
```

From a repository clone, run `bash examples/cli/minimal-run/run.sh` for a
[smoke test](claude-code-stock-analysis.html) of CLI preparation, publication
and receipt validation. It installs clawock from PyPI and needs no model key
or broker account. Your agent provider handles model costs. The package is
free and open source (MIT).

## Where does the data come from?

48 fetch and compute modules across 8 layers: Tencent, Yahoo, Eastmoney,
Polygon, SEC EDGAR, HKEX, Finnhub, Frankfurter, Reddit, Google News and more —
bilingual HK + US coverage, with multi-source fallback on critical paths. The
influencer radar scans eight public sources twice every trading day over a
rolling 48-hour lookback window (so weekend statements still surface before
Monday's brief), links statements to your holdings, and records misses as well
as hits.

## Why is it open source? What's the catch?

The system was already running — this is the author's own real account, with
the author's own money. Open-sourcing is how the ledger and the workflow are
kept honest. There is no paid tier, no advisory group, no copy-trading
subscription; whether you install it has no effect on the author's income.

## Can I use clawock for HK and US stock analysis in Claude Code or Codex?

Yes. Install the Python package (`pip install clawock`), initialize a workspace
with `clawock workflow install investment-decision`, and point Claude Code,
Codex, OpenClaw, DeepSeek Harness, or Antigravity at the installed `SKILL.md`
and `request.json`. See the
[Stock Analysis Skills guide](claude-code-stock-analysis.html) for harness
examples and the 5-minute quickstart.

## Does clawock use MCP or Agent Skills (`SKILL.md`)?

clawock uses portable **Agent Skills (`SKILL.md`)** and a local CLI/file
contract (`request.json` → `decision.json`) rather than requiring a resident
MCP server. Any agent that can read files, write JSON, and invoke shell
commands can run the workflow while keeping model credentials and research
tools inside your own runtime.

## Is this investment advice?

No. The repository contains real trading positions and is a personal record
and portable workspace — not investment advice, not a recommendation, and not
a copy-trading system. Every number may be stale by the time you read it.
