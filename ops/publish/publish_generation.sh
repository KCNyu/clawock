#!/usr/bin/env bash
# publish_generation.sh — put the generation currently in the workspace on the
# data branch, and ask for the site to be rebuilt.
#
# The dashboard writer calls this entry point for immediate and scheduled
# generations. Daily briefs can join their archive to the same push.
#
# Identity selection lives here rather than in each caller: a Python caller
# cannot source a shell file, and restating the deploy-key logic is exactly the
# duplication #316 removed for safe_push.sh.
#
# Idempotent and self-healing by construction — the store compares against what
# the branch actually holds, so a redundant call is a no-op and a call that
# failed last time repairs itself with no new information.
set -euo pipefail

WS_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$WS_ROOT" || exit 1

# shellcheck source=ops/publish/publish_identity.sh
. "$WS_ROOT/ops/publish/publish_identity.sh"

# Not `exec`: that replaces this shell, and with it the EXIT trap
# publish_identity.sh registered to wipe an Actions deploy key from the
# runner's temp directory (#1880). `set -e` still exits with its status.
if [ "${1:-}" = "--archive-only" ]; then
  shift
  publisher=publish_brief_archive.py
else
  publisher=publish_data_branch.py
fi
"${CLAWOCK_PUBLISH_PYTHON:-python3}" "$WS_ROOT/ops/publish/$publisher" --deploy --remote "${PUBLISH_REMOTE:-origin}" "$@"
