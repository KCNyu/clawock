# Releasing `clawock` to PyPI

Only the `clawock` distribution is published. It owns lifecycle, strategies,
scheduling, watchdogs and provider integrations. Declarative profiles and live
workspace data are inputs to that distribution, never packages of their own.

## Running the latest code on this host / 本机跑最新代码

**A release is for people who are not this host. Merging is what makes a fix
live here.** 本机不需要为每个修复发一次 release：合并即上线，发版只面向外部用户。

The desk installs the distribution **editable**
(`ops/host/install_clawock_launcher.sh`), so `~/.openclaw/workspace` is the
implementation rather than a copy of it, and a fast-forward changes behaviour
with no reinstall (`tests/test_clawock_launcher.py` holds that property). One
command applies a merge to the whole host:

```bash
ops/host/refresh_live.sh           # fast-forward, then reinstall only what moved
ops/host/refresh_live.sh --check   # what is pending; writes nothing, exit 1 if behind
```

What it decides, and why the four exceptions exist:

| what moved in the merge | what the desk needs | why |
|---|---|---|
| anything under `src/clawock/` | nothing beyond the fast-forward | the install is editable |
| `pyproject.toml` | `ops/host/install_clawock_launcher.sh` | pip recorded the dependency set and the `[project.scripts]` entry points at install time; a new console script does not exist until it is re-run |
| `examples/dsh/packages/clawock-dsh/**` | `ops/host/install_dsh_plugin.sh --restart` | pnpm installed a packed copy, not a link (#709) — no npm publish involved |
| `ops/host/agent-dispatch/**`, `ops/host/install_agent_dispatch.sh` | `ops/host/install_agent_dispatch.sh` (then `--check`) | the runner executes from a copy in `~/tools/agent-dispatch/`; each file is replaced by rename, so running tasks are not disturbed and nothing is restarted |
| `ops/host/task_queue_ops.py`, `ops/host/model_prices.json`, `ops/host/install_task_queue_ops.sh` | `ops/host/install_task_queue_ops.sh` — run and verified by `refresh_live.sh` | the runner and the desk's queue actions call the installed copy in `~/tools/agent-dispatch/`, which the editable install never reaches; content comparison also repairs drift when the checkout is already current; no service restart |

Do not read `clawock --version` as the answer to "what is running here". On an
editable install that number is the one pip recorded, and it says so itself once
the checkout moves past it:

```
clawock 0.1.5 (editable install of ~/.openclaw/workspace, which now declares
0.1.8 — the code that runs is the checkout's; re-run
ops/host/install_clawock_launcher.sh to refresh this metadata)
```

That drift is cosmetic and expected; it was still read as a missing feature once
([#745](https://github.com/KCNyu/clawock/issues/745)), which is why the string
now names the checkout. `git -C ~/.openclaw/workspace log --oneline -1` is
the real answer for the Python half, and for the plugin half it is the served
bundle: since dsh 0.1.2 a client bundle has no per-plugin URL, and since
0.3.0-rc.1 the module graph no longer has an unauthenticated route either, so
the one place the revisioned URL is published is the boot graph the shell
inlines for the browser (`__DSH_BOOT__`, which needs a session the local
pairing token buys). `ops/host/dsh_client_bundle.py` reads that graph, fetches
`clawock-dsh`'s bundle and compares the bytes against
`examples/dsh/packages/clawock-dsh/lib/client.js` (the response carries a
trailing `sourceMappingURL` comment the file does not); `refresh_live.sh` runs
it, and the launcher version, after it installs anything. Exit 1 means the desk
serves another build, exit 2 that it could not be checked.

Cut a release when the outside world needs the change — a PyPI/npm user, a
documented install line, a version a skill contract names — and batch fixes into
it. The rest of this page is that path.

### Private memory mirror

The mirror sends nonempty commit summaries to the desk's configured Telegram
target. It uses the same OpenClaw transport as patrol filing and keeps the
`Notifier` readiness checks, retries for definite failures and per-event
receipts (`private-mirror:<commit>`). An unconfirmed send leaves the
`notified-telegram` cursor pending. When that cursor is missing, the mirror seeds
it from the old `notified` cursor to avoid replaying already announced commits.
Market briefings, intraday alerts and other workflows keep their delivery policies.

Confirm a test message with a Telegram message ID before cutting over. After
refreshing the live checkout, point the host's mirror script at
`clawock.automation.memory_mirror.notify_commit`. Call it with the existing
sync lock held and pass the mirror state directory, summary callback, commit
URL, profile Telegram target and notification logger. Retain the prior host
script for rollback and keep both cursors and the receipt directory in place.

## CI before merge

The `CI` workflow classifies the changed paths before installing dependencies.
Code changes run the full Python suite on four Ubuntu runners. Each test file
belongs to exactly one shard and one worker, so module fixtures run once; `validate` requires all four shards and
combines their coverage before applying the package and settlement-core floors.
Independent schema and package checks run alongside the suite. Dashboard browser
cases run on four separate runners; layout and decision-map contracts run once.
`validate` also requires every selected browser shard to pass. The
checkout retains Git history because dashboard tests verify public provenance.

README, changelog and `docs/` edits alone do not trigger CI on `master` pushes.
On PRs they skip tests, builds and Python lint, but retain file-safety checks and
CodeQL. The external `CodeQL` required check is produced by SARIF processing;
skipping the whole PR workflow would leave it pending indefinitely. The ruleset
and its alert enforcement are unchanged. Skills and agent instructions remain
executable inputs and still run the full suite. Weekly and manual runs cover
all lanes, including document contracts.

New commits cancel older runs of the same PR. Each `master` push has a separate
concurrency group, so neither a running nor a pending older commit is replaced.
Coverage publishing consumes the combined report without rerunning tests.

## One-time setup (kcn, on the publisher side)

Trusted publishing is used instead of an API token, so nothing long-lived sits
in repository secrets. Configure the PyPI publisher at
<https://pypi.org/manage/account/publishing/> with:

| field | value |
|---|---|
| PyPI project name | `clawock` |
| Owner | `KCNyu` |
| Repository name | `clawock` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

Repeat on <https://test.pypi.org/manage/account/publishing/> with environment
name `testpypi` to be able to rehearse.

The npm side has its own trusted publisher, configured on the package's
settings page (<https://www.npmjs.com/package/clawock-dsh/access>). The release
workflow publishes `clawock-dsh` through it, with no `NODE_AUTH_TOKEN` anywhere:

| field | value |
|---|---|
| Package | `clawock-dsh` |
| Organization or user | `KCNyu` |
| Repository | `clawock` |
| Workflow filename | `release.yml` |
| Environment name | blank — the npm job declares no GitHub environment |
| Allowed actions | `npm publish`, `npm stage publish`, `npm dist-tag` |

A new npm trusted publisher stays **pending validation** until the first
successful publish from that exact repository/workflow. That first publish is
what validates it; a release that authenticates with a token instead leaves the
configuration pending and it can expire. The workflow therefore grants
`id-token: write`, sets no token, and has a step that refuses to run if
`NODE_AUTH_TOKEN` is present. That step also strips the empty registry token entry which
`actions/setup-node`'s `registry-url` writes: with no token, npm treats that
line as configured credentials and skips the OIDC exchange (the registry then
answers 404, which looks like a missing publisher). npm's trusted publishing
requires npm CLI ≥ 11.5.1 and Node ≥ 22.14; `clawock-node` pins npm 11.21.2 on
Node 22.

Then create the two GitHub environments (`Settings → Environments`): `pypi` and
`testpypi`. Adding yourself as a required reviewer on `pypi` is worth it — the
release job then waits for an explicit approval, and a version number, once
published, cannot be reused even after a yank.

## Rehearse on TestPyPI

`Actions → Release → Run workflow`, leaving `repository` at `testpypi`. This runs
the same build and the same isolated-install check without touching the real
index.

## Release

```bash
# NEXT is the version being released: one above what pyproject.toml holds now.
# (Not a literal here on purpose — a copied number is either already tagged or
# publishes a released version again.)
NEXT=X.Y.Z
# version lives in exactly one place
sed -i "s/^version = .*/version = \"$NEXT\"/" pyproject.toml
# then write the CHANGELOG.md entry for that version, in the same PR
# ...open a PR, merge it, then tag the merge commit
git tag "v$NEXT" && git push origin "v$NEXT"
```

The workflow refuses a tag that disagrees with `pyproject.toml`, because a
mismatch publishes a version nobody asked for under a name the changelog already
uses for something else.

### A `v*` tag cannot be moved or deleted once pushed

Ruleset `21184290` (`target: tag`, `refs/tags/v*`) carries `deletion`, `update`
and `non_fast_forward`. It exists because `--verify-tag` only checks that a tag
exists, not that it still points where it did: a moved tag puts different code
behind a version number that has already been announced, and this repository has
already shipped one same-version-two-builds incident on the npm side (#712).

**So a mistyped tag cannot be fixed in place.** The recovery is deliberate
friction, not a bug:

```bash
gh api -X PUT repos/KCNyu/clawock/rulesets/21184290 -f enforcement=disabled
git push --delete origin "v$MISTYPED"   # the tag just pushed by mistake, never a released version; or force it to the right commit
gh api -X PUT repos/KCNyu/clawock/rulesets/21184290 -f enforcement=active
```

Prefer burning the next patch number over reopening the gate. Reaching for the
`disabled` switch on a tag that has already been published anywhere — PyPI, npm,
a GitHub Release — is the wrong move regardless: those consumers kept a copy,
and moving the tag only makes the three disagree.

One trap worth knowing, because it cost a real tag to find: `non_fast_forward`
alone does **not** stop this. Moving an old release tag *forward* onto newer code
is a fast-forward, so it passes that rule — `update` is the one that blocks it.
Verify rules like this on a throwaway tag, never on a published one.


After real PyPI publication succeeds, the same workflow creates the matching
GitHub Release, attaches the verified sdist/wheel and renders only that version's
`CHANGELOG.md` section plus its versioned PyPI link. TestPyPI dispatches do not
create a public GitHub Release, and a failed PyPI upload cannot leave one behind.

`tests/test_versions_agree.py` refuses a bump whose `CHANGELOG.md` entry is
missing, which is why the entry belongs in the same PR as the bump. Writing it
afterwards means the artifact is already on PyPI describing itself as something
nobody wrote down, and a published version cannot be replaced — only superseded,
which is what 0.1.1 cost.

## The npm side: `clawock-dsh` (DSH skill package)

The DSH skill package rides the same version train as the Python package.
`ops/publish/publish_dsh_plugin.sh` is the single entry point for every npm
publication path — release.yml and a human both go through it:

```bash
# Publish whatever version examples/dsh/packages/clawock-dsh/package.json declares
NPM_TOKEN=... ops/publish/publish_dsh_plugin.sh

# Standalone npm bump (no GitHub Release, no PyPI): the version is explicit
NPM_TOKEN=... ops/publish/publish_dsh_plugin.sh "$NEXT"
```

`NPM_TOKEN` is the npm registry auth token for a **local** publish; a userconfig
with registry auth works too. In GitHub Actions the script receives no token:
the release workflow publishes through the package's npm trusted publisher, and
npm exchanges the job's OIDC identity for a short-lived publish credential.
Before touching the registry it rebuilds the plugin artifacts (`npm install
--include=dev && npm run build` — src → lib + Typert generation, so the
published package never ships stale committed output) and runs `npm pack
--dry-run` to verify the package, its
`skills/investment-decision/SKILL.md`, and the generated
`lib/typert.remote-client.js` all exist.

On a `v*` tag the workflow's `npm` job calls the same script with the version
read from `pyproject.toml` (the tag–version gate in the `build` job has already
refused a mismatch, so tag refs and branch dispatch refs agree), publishing PyPI
and npm together; the GitHub Release is created only after both publishers
accepted (`needs: [publish, npm]`). PR pushes and TestPyPI dispatches never
touch npm.

### The registry readback is its own job

`npm publish` exiting 0 does not prove the registry serves this build (#712),
so the `npm-readback` job downloads `clawock-dsh@<version>` and compares it with
a fresh build of the same commit (`publish_dsh_plugin.sh --verify-only`). It is
red on a real mismatch, or when the registry still does not serve the version
after `DSH_READBACK_TIMEOUT_S` (900s by default); npm's own error line
(`ETARGET`, `E404`, …) is in the log.

It is not in `github-release`'s `needs`, on purpose. Since 2026-09-29 the npm
registry accepts a publish before it serves it ("Your package is being
processed and may take a few minutes to become available"): 0.3.0 was accepted
at 01:08:21Z and served from 01:10:59Z. The readback then lived inside the npm
job, gave up after 41s — its retries were also replaying npm's cached packument
(`max-age=300`) instead of asking the registry — and the red npm job skipped
the GitHub Release of a version that npm, PyPI and the pushed tag all already
carried. A readback verdict is about a publish that cannot be undone; holding
the Release back does not repair it.

When a tag run goes red anyway, **Re-run failed jobs** on that run is the
repair: the publish script skips `npm publish` when the registry already holds
the version (so a re-run cannot die on "cannot publish over the previously
published version"), and a re-run `npm` job that succeeds lets `github-release`
run.

### Re-run the npm side alone (no PyPI, no GitHub Release)

A version whose PyPI upload already succeeded while its npm job died (v0.1.6:
the runner's npm crashed with `Exit handler never called!`) is half-published —
superseding it would burn a whole version number. The workflow has a dispatch
mode that publishes just `clawock-dsh` and cannot create a GitHub Release:

```bash
# version is read from pyproject.toml; run from master or the v* tag
gh workflow run release.yml --ref master -f repository=pypi -f npm_only=true
```

`npm_only` skips the PyPI publish job (the index already holds that version,
and re-uploading it is a hard failure), and `github-release` still requires a
`v*` tag — so the dispatch ends with the npm side fixed and no release behind
it.

### The lockfile must not bake in a mirror registry

npm installs from the lockfile's `resolved` URLs, not from the configured
registry. Regenerating `examples/dsh/packages/clawock-dsh/package-lock.json` on a machine
whose npm points at a mirror writes mirror URLs into it — on 2026-08-17 that
made the v0.1.6 npm job die: the GitHub runner cannot reach
`mirrors.tencentyun.com`, every tarball fetch stalled through npm's retry
ladder, and npm exited with `Exit handler never called!`.

Keep the lockfile on `registry.npmjs.org` URLs (`npm install --package-lock-only
--registry=https://registry.npmjs.org` regenerates it), and the release
workflow additionally sets `npm_config_replace_registry_host=always`, so any
future mirror-poisoned lockfile is rehosted to the configured registry instead
of failing the run. Using a mirror locally is fine (`~/.npmrc` with
`replace-registry-host=always` makes local installs rehost to it) — the repo
lockfile itself stays canonical.

## One version, three places

A release version is declared in `pyproject.toml`, and two other places must
not disagree with it:

- `pyproject.toml` — what PyPI publishes; the workflow refuses a tag that
  disagrees with it
- `examples/dsh/packages/clawock-dsh/package.json` — what npm publishes; the publish script
  bumps it to the version it is given
- `CHANGELOG.md` top entry — what the version claims to contain

`tests/test_versions_agree.py` enforces the `pyproject.toml` and `CHANGELOG.md`
half in CI: the newest changelog entry must be the `pyproject.toml` version,
entries must be unique and newest-first, and the changelog must be reachable
from the package metadata. A bump that updates `pyproject.toml` alone meets a
red `validate` before any tag can be cut.

`package.json` has no CI check, on purpose. On a `v*` tag the publish script
sets it to the tag's version, so a release cannot ship the two apart; between
releases a standalone npm bump (`ops/publish/publish_dsh_plugin.sh` without a
GitHub Release) may leave it ahead of `pyproject.toml`, and an equality test
would turn that supported path red.

## The bump is idempotent

`npm version <same>` exits non-zero (#617), so both publish paths compare
first: when `package.json` already sits at the target version — a re-run after
a partial failure, for instance — the bump is skipped with no error and the
flow proceeds straight to publish. Running the standalone command twice is
safe.

## What the release job proves before it publishes

- `twine check` on both the sdist and the wheel.
- The tag matches the packaged version.
- The matching changelog section exists exactly once and becomes the GitHub
  Release notes; the built sdist/wheel are attached only after PyPI succeeds.
- A clean virtualenv installs the wheel and completes one real run —
  `clawock init` → `clawock run prepare` → `clawock run publish` — under
  `env -i`, with no checkout, no OpenClaw, no KCNyu workspace and no inherited
  environment, then asserts the receipt carries a 32-character `generation_id`
  and both the supplied artifact and its manifest.

That last step is the acceptance criterion of #379, executed against the exact
artifact about to ship rather than against the source tree.

## ClawHub public skills

After GitHub Release succeeds, a separate read-only job syncs the ten reviewed
folders in `examples/openclaw-skills/` and the investment-decision skill in
`examples/openclaw/`. Review version references inside the guides in the bump PR.
The job compares the tag with the stable package version, sends its CHANGELOG
section and preserves each existing display name and tags pointing at latest.
It skips published versions and refuses downgrades. New slugs require separate
registration and review. TestPyPI and npm-only runs skip this job.

Set the Actions repository secret `CLAWHUB_TOKEN` for the existing publisher
`kcnyu` in Settings → Secrets and variables → Actions. Use a dedicated
publish token with the narrowest available scope. For rotation, replace the
secret, verify a preview, then revoke the previous token. Never log it or pass
it as a command argument. The pinned CLI 0.28.3 accepts MIT-0 terms on publish.
Its config reader gets credentials in memory via `clawhub_config.mjs`.
Recheck authentication and license handling before changing the pin.

Preview with authentication and CLI `--dry-run` from master. Repair only on
a released tag **containing this workflow** (v0.5.2 predates it). Both modes
skip the common build and all PyPI, npm and GitHub Release jobs. Leave
`npm_only` false. Omit `clawhub_slug` for all eleven skills.

```bash
gh workflow run release.yml --ref master -f clawhub=preview
gh workflow run release.yml --ref "v$NEXT" -f clawhub=repair -f clawhub_slug=clawock
clawhub inspect clawock --json | jq '{version: .latestVersion.version, verdict: .moderation.verdict}'
```

A missing secret fails the job. Skills run serially with one retry for failed
lookups. Check the job summary for each result. A failed upload can still have
reached the registry. Check publisher status and wait for pending scans before
repairing a missing version. Submitted or pending means public visibility is
still unconfirmed. Check the version and moderation verdict again after scans.
