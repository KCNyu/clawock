# Brief harness behavior evaluations

Run `python3 evals/run.py --trials 3` from a checkout installed with the
`test` extra. Use `--track regression` or `--track capability` for one set.
CI's required validation includes both for code edits, including skills and
cron payloads.

The case registry refers to existing fixture graders and records their Git
line provenance. The regression track includes incidents such as stale prose
paired with fresh numbers, leaked private-topic text, watchdog delivery
masking a publication failure, and repair tools turning a delivered cron red.
It also includes negative guards derived from those production boundaries.
The capability track checks an accepted fallback, bounded context, resolvable
citations and staged skill delivery. The citation dimension has its own score.

Every trial starts a fresh process on the same inputs. For each test method,
all parameter instances must succeed for that trial to pass. A skipped grader
counts as a failure. Pass@k counts a case with any passing trial and pass^k
counts a case only when all trials pass. This offline suite measures the
deterministic harness and instruction contracts. Future live model graders
need a separate track with recorded outputs and human calibration.

The baseline on the post-split commit had 22 regression and 4 capability
cases, including 6 citation cases, with pass@3 and pass^3 equal to 1.0.

## Recorded instruction ablations

`python3 evals/check_ablation.py --registration REGISTRATION.json --evidence EVIDENCE.json`
checks recorded A/B/C experiments without calling a model. Versioned input examples
are in `tests/fixtures/ablation/`; these are synthetic contract fixtures, not measured
model results. CI runs the example and the negative cases in
`tests/test_ablation_evidence.py`.

Freeze the registration bytes before starting any run; receipts bind their SHA-256.
The recorder must derive corpus scopes, nontext fingerprints and context audits from
actual inputs/transcripts, including built-in skill catalogs. File-open counts alone
do not establish model-visible context. The checker validates receipt consistency,
not the truth of the recorder or the quality of the rubric. A successful comparison
is evidence about the registered tasks and corpus, not authorization to delete files.

## Trajectory-derived regressions

Run `python3 evals/sample_trajectory.py --limit 10` locally to find failed
OpenClaw turns followed by a successful turn in the same session. Use
`--session-id UUID` to inspect one trajectory. A later success is a candidate
for inspection. Check the private source to confirm it was a retry and select
the observed behavior worth replaying.

The sampler writes a mode-0600 receipt under
`~/.local/state/clawock/trajectory-regression/`. It stores scrubbed trace and
session identifiers and event positions, leaving prompts, responses and tool
payloads in OpenClaw's local files. Event `seq` can restart on retry, so the
receipt also records the one-based JSONL line number. Keep the receipt and
its fingerprint salt local. For `cases.json`, use only the receipt's
`registry` stub and add the deterministic fixture's pytest node. Recreate the
relevant shape with neutral fixture data and run
`python3 evals/run.py --track regression`.

The first trajectory case replays a reported usage event with no visible reply,
followed by a successful retry. The existing Anthropic client already retries
an empty reply, so the replay is green on the original implementation. The
fixture exercises the same failure shape through Clawock's client. The recorded
retry occurred in OpenClaw.
