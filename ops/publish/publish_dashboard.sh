#!/usr/bin/env bash
# Publish the dashboard during the desk windows. Send health receipts on
# their independent twenty-minute schedule.
#
# Concurrency: holds /tmp/dashboard_publish.lock (the same lock the host harness
# rebuild takes, see _harness_common.DASHBOARD_PUBLISH_LOCK) for the WHOLE
# build→commit→push critical section, so a host cron and this publisher can never
# race on the generated file. `flock -n` → if a build is already in flight, skip
# this tick rather than pile up.
#
# The bot identity now lives with the only thing that still writes a commit —
# `publish_data_branch.py` injects it per invocation into `commit-tree`, never
# into git config (see feedback-commit-identity-kcnyu).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WS="${CLAWOCK_WORKSPACE:-$REPO}"
LOCK="/tmp/dashboard_publish.lock"
# A materialized copy of the published generation for build recovery.
PREVIOUS_DIR="$WS/.data-plane.cache"
cd "$REPO"

minute=$(TZ=Asia/Hong_Kong date +%H:%M)
health_failed=0
case "$minute" in
  *:00|*:20|*:40)
    if ! (
      set -e
      /root/.local/bin/clawock-cron-heartbeat --publish &&
      /root/.local/bin/clawock-workflow-outcomes --publish &&
      python3 ops/publish/cron_receipts.py
    ); then
      health_failed=1
    fi
    if ! python3 ops/host/report_due_method_trials.py; then
      echo "publish_dashboard: expired method trial report failed; will retry next tick" >&2
    fi
    ;;
esac

# HK morning and afternoon, and the US before and after Hong Kong midnight.
# Each window has its own half-hour phase. The 23:55 slot includes the 23:50 NAV.
case "$minute" in
  10:10|10:40|11:10|11:40|14:08|14:38|15:08|15:38|23:25|23:55|0[0-2]:08|0[0-2]:38) ;;
  *) exit "$health_failed" ;;
esac

# Take the lock on fd 9 for the whole critical section. -n yields if a build
# is already in flight.
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "publish_dashboard: another build holds the lock — skipping this tick"
  exit 0
fi

# Fetch first so we build on top of the latest sidecars other writers pushed.
git fetch -q origin master data-plane || true
git merge -q --ff-only origin/master 2>/dev/null || true

# Failure here leaves the build without a fresh recovery source. The store
# still fetches and compares its own parent before deciding whether to publish.
sync_scan_sidecars=()
if [ "${CLAWOCK_DATA_PLANE_ONLY:-}" = 1 ]; then
  sync_scan_sidecars=(--sync-scan-sidecars "$WS")
fi
if ! python3 ops/pages/fetch_data_plane.py --into "$PREVIOUS_DIR" "${sync_scan_sidecars[@]}"; then
  echo "⚠ publish_dashboard: could not read the published generation — this tick" >&2
  echo "  builds workspace-only and may republish without a real change" >&2
fi

# Preserve the last real build/push verdict for the independent receipt uploader.
# Record it under the same lock as the build and publication.
mkdir -p "$WS/logs"
output=$(mktemp "$WS/logs/.dashboard-publish.XXXXXX")
build_status=0
publish_status=none

# Capture the newest workflow evidence for the generation being built.
{
  /root/.local/bin/clawock-workflow-outcomes --publish &&
  /root/.local/bin/clawock dashboard-build --previous "$PREVIOUS_DIR/assets/data/dashboard.json" --skip-if-unchanged
} >"$output" 2>&1 || build_status=$?

if [ "$build_status" = 0 ]; then
  # Decision-map diagnostics are best effort. The dashboard generation owns
  # the commit and its matching monetary inputs.
  if ! /root/.local/bin/clawock decision-map >>"$output" 2>&1; then
    echo "warn: decision-map refresh failed" >>"$output"
  fi
  publish_status=0
  bash ops/publish/publish_generation.sh --join-audit >>"$output" 2>&1 || publish_status=$?
fi

PYTHONPATH="$REPO/src" python3 -c '
import sys
from pathlib import Path
from clawock.harness._harness_common import _record_dashboard_build

build, publish, output, workspace = sys.argv[1:]
_record_dashboard_build(build == "0", None if publish == "none" else publish == "0",
                        Path(output).read_text(errors="replace"), Path(workspace))
' "$build_status" "$publish_status" "$output" "$WS" || health_failed=1
cat "$output"
rm -f "$output"
if [ "$build_status" != 0 ] || [ "$publish_status" != 0 ] || [ "$health_failed" != 0 ]; then
  exit 1
fi
