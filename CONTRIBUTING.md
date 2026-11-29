# Contributing to clawock

Contributions cover the portable Python package, workflow packs, skills, tests,
docs, the DSH package and its dispatch runner, and the release, Pages, and CI
entry points. Changes should work with the contributor's own deployment.
Use example profiles and test data for development. Keep instance settings and
generated holdings or reports out of a code PR.

## Describe behavior changes

For changes beyond a typo, describe the observed behavior, the expected
result, and a way to verify the fix. Report security issues through the
[security policy](.github/SECURITY.md).

## Work in a separate checkout

```bash
git fetch origin master
git worktree add -b <your-branch> ../clawock-change origin/master
cd ../clawock-change
python -m pip install -e '.[test]'
python -m pytest -q tests/test_relevant_behavior.py
```

Choose the targeted tests for your change. Follow the surrounding Python or
JavaScript style and reuse the existing owner for policies and data contracts.
Update the caller, test, and documentation together when changing an interface.
Keep generated docs synchronized with their owning script. For diagram and
README numbers, use the evidence source checked by CI.

## Open a pull request

Push the topic branch and open a PR against `master`. Describe the user impact,
reproduction or replay, and validation. Required checks include `validate`,
lint, and CodeQL. CI runs the full suite and a Dashboard build on applicable
changes. Add a regression check when the existing tests miss your change.

Authors review their own diff and required checks. Request a cross-agent or
external review when the maintainer asks for one. Do not post a review from a
shared maintainer account. Squash-merge only once the required checks pass.
Never push code directly to master or bypass branch protections. Use a
`codex/<task>` or `claude/<task>` branch for an assigned agent change. Deploy
merged changes to the live checkout through
[`ops/host/refresh_live.sh`](docs/operations/release.md), which stays on master.
Use the checked-in Git hooks and keep personal credentials and local state
out of Git.

By contributing, you agree to the repository's MIT license. See
[NOTICE](NOTICE) and [third-party licenses](THIRD_PARTY_LICENSES/) for other terms.

## Reference data

An independent checkout can use any supported workspace with
`CLAWOCK_WORKSPACE`. CI hydrates a frozen public regression workspace
for tests that exercise existing book shapes and historic calculations.
The scheduled off-host reports read their verified generation from data-plane.
Runtime writers keep the live book, snapshots and report artifacts outside the
product index.
