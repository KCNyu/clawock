#!/usr/bin/env python3
"""Classify a change range into the CI lanes — the single source of truth.

Three gates in ci.yml (the validate detector, the lint scope, the CodeQL
push gate) used to carry three inline copies of overlapping
diff-classification bash. Copies drift: #750 and the config-directory lesson
both came from exactly that. This script is now the only place that knows
what a changed path means for CI, and tests/test_push_scope.py drives it
with synthetic file lists so lane behaviour is asserted without git or
GitHub.

Lanes emitted (GITHUB_OUTPUT `key=value` lines, or --json):

  code       run the Python suite / schema checks
  book       only the runtime-written book changed (portfolio.json, plans,
             the decision ledger, the EOD archive): run every data gate and
             the tests marked `book`, which read the committed book itself,
             instead of the whole suite. False whenever `code` is True — a
             range that also changes code runs everything.
  ui         dashboard browser contract needed (implies code)
  dsplugin   Decision Studio plugin contracts needed (implies code, #2199)
  workflows  a workflow file itself changed (drives the lint gate)
  analysable  at least one path CodeQL should analyse; False when every
              changed path is automation-written runtime data, and False on
              an empty diff. Undiffable ranges never reach here: the caller
              answers --everything before invoking this script, failing
              toward running.

Glob lanes use fnmatchcase, where `*` crosses `/` exactly like a shell
`case` pattern. The ui/dsplugin lanes match paths with regular expressions.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys

# Files whose change must run the suite. Keep in sync with the push trigger's
# positive path list in ci.yml — test_ci_trigger_paths.py holds both halves.
DOC_GLOBS = ["docs/*", "README.md", "README.zh.md", "CHANGELOG.md",
             "CODE_OF_CONDUCT.md", "examples/README.md", "site/README.md"]


def is_documentation(path: str) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in DOC_GLOBS)


CODE_GLOBS = [
    "src/*",
    "ops/*",
    "tests/*",
    "evals/*",
    ".githooks/*",
    ".devcontainer/*",
    "pyproject.toml",
    "pytest.ini",
    "portfolio.json",
    "memory/*-plan.json",
    # The ledger itself (#1063). It is the sole input of three gates in the
    # validate job — plan-origin cross-check, per-row schema, settle
    # idempotence — and was in no lane, so a commit that touched ONLY
    # decisions.jsonl ran none of them. That is how a fabricated row reached
    # master on 2026-08-26 and how its removal had to be verified by a manual
    # workflow_dispatch. Named exactly, not `memory/*.jsonl`: the sibling
    # other archive/history files are automation output nothing validates.
    "memory/decisions.jsonl",
    "memory/archive/eod-history.csv",
    "memory/theses/*",
    "memory/earnings/*",
    "memory/entry-gates/*",
    # Hand-maintained registry (themes, listed peers, names), not automation
    # output: tests/test_fetch_peers_cli.py reads the real file as a contract,
    # and a change to it alone used to run nothing (#2527).
    "memory/peer-map.json",
    "assets/data/overview.json",
    "assets/data/dashboard.json",
    "config/*",
    ".github/workflows/*",
    ".github/actions/*",
    # Issue chooser/templates are test inputs (public-entry contracts, #2240).
    ".github/ISSUE_TEMPLATE/*",
    "skills/*",
    "site/tools/*",
    # Brand marks, icons and the README diagrams are read byte-for-byte by
    # test_brand_assets / test_readme_diagrams; a change to only them ran
    # nothing (#2215). `*` crosses `/`, so this covers icons/ and harness/.
    # The screenshot bot's four outputs (dashboard.gif, social-card.png,
    # shadow-backtest.png, dsh-decision-mind.png) stay out on purpose: that
    # workflow validates them itself and its Sunday commit starts no CI.
    "site/assets/*.svg",
    "site/assets/icons/*",
    # Hand-taken README screenshots (test_readme_renders_off_github resolves them).
    "site/assets/claude-code-terminal.png",
    "site/assets/decision-card-example.png",
    "site/assets/dsh-dispatch-queue.png",
    "site/assets/dsh-patrol-page.png",
    "site/assets/dsh-stats-layer.png",
    "site/assets/dsh-task-detail.png",
    "site/assets/openclaw-cron.png",
    "examples/cli/*",
    "examples/profiles/*",
    "examples/claude-code/*",
    "examples/codex/*",
    "examples/antigravity/*",
    "examples/openclaw-skills/*",
    "examples/strategy-plugin/*",
    "site/_config.yml",
    "site/404.html",
    "site/llms.txt",
    "site/faq.md",
    "site/claude-code-stock-analysis.md",
    "site/ai-decision-audit.md",
    "site/robots.txt",
    "site/briefs.md",
    "site/manifest.webmanifest",
    ".gitignore",
    "examples/*/SKILL.md",
    "examples/*/references/*",
    "docs/research/run-cards/*",
]

# The book: files the runtime loop writes on its own schedule (price refreshes,
# intraday postflights, the brief, EOD archive) that the validate job checks as
# data. They stay in CODE_GLOBS so a range touching them is never unchecked, but
# a range touching nothing else has no code to test: its checks are the data
# gates (schema, ledger audit, rebuild + money reconciliation, determinism) and
# the `book`-marked tests that read these files from the checkout. Before this
# lane every intraday refresh — ~24 master pushes a day — ran ~6,000 tests and
# a wheel build against a tree whose code had not moved. Hand-maintained inputs
# (peer-map, research artifacts) are deliberately not here: an edit to them is
# authored like code and runs the suite like code.
BOOK_GLOBS = [
    "portfolio.json",
    "memory/*-plan.json",
    "memory/decisions.jsonl",
    "memory/archive/eod-history.csv",
]

# Automation-written runtime data: no analysable code, so the CodeQL matrix
# skips a push that touches nothing outside this set. overview.json and
# dashboard.json are deliberate exceptions by specificity: they sit in
# CODE_GLOBS above (the suite validates the projections), while CodeQL still
# skips them because a payload-only change contains nothing analysable — the
# same split the pre-merge files enforced with two different mechanisms.
DATA_GLOBS = [
    "assets/data/*",
    "memory/*",
    "logs/*",
    "site/assets/data/*",
    "portfolio.json",
    "monitor_state.json",
    "openclaw-workspace-state.json",
]

# Started byte-identical to the grep -E patterns the inline detector carried.
# `site/_layouts/` and `site/decimap/` were added after the shared header
# shipped a two-row nav to every phone: `site/index.html` is `layout: null`, so
# the dashboard contract never renders the layout, and nothing in this pattern
# used to make a change to it run a browser at all.
UI_RE = (r"^(\.github/(workflows/ci\.yml$|actions/clawock-playwright/)|"
         r"site/assets/(css|js)/|site/index\.html$|site/_layouts/|"
         r"site/decimap/|src/clawock/publish/decision_map\.py$|"
         r"tests/(dashboard_perf|dashboard_engines)\.cjs$|tests/dashboard_effects\.json$|"
         r"tests/browser_shard\.cjs$|tests/(dashboard_tab_runtime|dashboard_daily_sessions|site_layout_mobile|decimap_board)\.spec\.js$)")
# `quota.mjs` imports the package's built lib/balance.js and the plugin spec pins its wording.
DSPLUGIN_RE = (r"^(.github/actions/clawock-node/|examples/dsh/|ops/host/agent-dispatch/quota\.mjs$|"
               r"ops/host/patrol\.sh$|ops/host/agent-dispatch/resource-pressure\.sh$|"
               r"tests/(decision_studio_plugin|workbench_fsm|workbench_typography|workbench_tokens|workbench_overlap)\.spec\.js$|tests/dsh_plugin_package_contract\.mjs$)")

WORKFLOWS_PREFIX = ".github/workflows/"

ZERO_SHA = "0" * 40


def classify(files: list[str]) -> dict[str, bool]:
    ui_re = re.compile(UI_RE)
    ds_re = re.compile(DSPLUGIN_RE)
    code = ui = dsplugin = workflows = False
    book_only = True
    # An empty diff analyses nothing; otherwise at least one path outside the
    # automation-data set makes the range worth analysing (mirrors the
    # ignore-list semantics the standalone codeql.yml trigger used to have).
    analysable = bool(files) and any(
        not any(fnmatch.fnmatchcase(f, g) for g in DATA_GLOBS) for f in files
    )
    for f in files:
        if not f:
            continue
        if any(fnmatch.fnmatchcase(f, g) for g in CODE_GLOBS):
            code = True
            if not any(fnmatch.fnmatchcase(f, g) for g in BOOK_GLOBS):
                book_only = False
        if ui_re.search(f):
            ui = True
            code = True
        if ds_re.search(f):
            dsplugin = True
            # The suite reads the plugin tree too: test_decision_trace_parity
            # pins the dashboard and plugin decision-trace constants to each
            # other, and the node contracts never look at src/clawock (#2199).
            code = True
        if f.startswith(WORKFLOWS_PREFIX):
            workflows = True
    # ui/dsplugin set `code` themselves, and none of their paths is a book
    # file, so a book-only answer here is exact: every code-lane path matched
    # BOOK_GLOBS and nothing else asked for the suite.
    book = code and book_only and not (ui or dsplugin)
    if book:
        code = False
    return {
        "book": book,
        "code": code,
        "ui": ui,
        "dsplugin": dsplugin,
        "workflows": workflows,
        "analysable": analysable,
    }


EVERYTHING = {
    # Undiffable ranges run the whole suite, which already covers the book.
    "book": False,
    "code": True,
    "ui": True,
    "dsplugin": True,
    "workflows": True,
    "analysable": True,
}


def _has_commit(rev: str) -> bool:
    return subprocess.run(
        ["git", "cat-file", "-e", f"{rev}^{{commit}}"], capture_output=True,
    ).returncode == 0


def fetch_missing(*revs: str) -> None:
    """Bring the ends of the range into a shallow checkout, best effort.

    `actions/checkout` defaults to depth 1, so in a job that checks out only
    the pushed commit `event.before` is not there — and for a pull request
    neither is the head, since the checkout is the merge commit. Without them
    `changed_files` answers None and the job does everything: smoke-data-fetch
    and portable-workflow ran in full on every runtime data push and every
    docs-only PR, the work their own lane gate exists to skip. A failed fetch
    leaves it at that, which is the safe direction.
    """
    for rev in revs:
        if rev and rev != ZERO_SHA and not _has_commit(rev):
            subprocess.run(
                ["git", "fetch", "--quiet", "--no-tags", "--depth=1", "origin", rev],
                capture_output=True,
            )


def changed_files(base: str, head: str) -> list[str] | None:
    """Files changed in the range, or None when the base is unusable.

    An unknown head is not answered: it is the commit under test, and a
    detector that classified around it would gate on nothing (#1774).
    """
    if not base or base == ZERO_SHA:
        return None
    if not _has_commit(base):
        return None
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", base, head],
        check=True,
        capture_output=True,
        text=True,
    )
    return [line for line in out.stdout.splitlines() if line]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="", help="range start (event.before)")
    parser.add_argument("--head", default="HEAD", help="range end")
    parser.add_argument(
        "--everything",
        action="store_true",
        help="skip diffing; report every lane as changed",
    )
    parser.add_argument(
        "--files-from",
        help="classify this newline-separated path list instead of running git ('-' = stdin)",
    )
    parser.add_argument(
        "--fetch-missing",
        action="store_true",
        help="fetch --base/--head from origin first when a shallow checkout lacks them",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)

    if args.everything:
        lanes = dict(EVERYTHING)
    elif args.files_from:
        text = (
            sys.stdin.read()
            if args.files_from == "-"
            else open(args.files_from, encoding="utf-8").read()
        )
        lanes = classify(text.splitlines())
    else:
        if args.fetch_missing:
            fetch_missing(args.base, args.head)
        files = changed_files(args.base, args.head)
        lanes = classify(files) if files is not None else dict(EVERYTHING)

    if args.json:
        print(json.dumps(lanes, sort_keys=True))
    else:
        for key in sorted(lanes):
            print(f"{key}={'true' if lanes[key] else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
