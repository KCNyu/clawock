#!/usr/bin/env bash
# Rebuild and publish the dashboard. Health receipts reach Cron Health Check
# through a separate snapshot on the same schedule.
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

# --previous: this build is published, so it opts in to restoring cards whose
# memory/.tmp sidecar is missing (#262 slice 2 made workspace-only the default).
# On this host the sidecars are present, so it is a no-op — it is here so a
# degraded run publishes the last good cards instead of blanking them.
/root/.local/bin/clawock-cron-heartbeat --publish
/root/.local/bin/clawock-workflow-outcomes --publish
health_failed=0
if ! python3 ops/publish/cron_receipts.py; then
  health_failed=1
fi
# Local frozen-trial reports are independent of dashboard publication.
if ! python3 ops/host/report_due_method_trials.py; then
  echo "publish_dashboard: expired method trial report failed; will retry next tick" >&2
fi
# --skip-if-unchanged (#846): the inputs' fingerprint is hashed first and an
# unchanged desk skips the whole rebuild (~12MB of JSON parsing + settlement,
# 72x/day before the gate). A changed desk builds exactly as before.
/root/.local/bin/clawock dashboard-build --previous "$PREVIOUS_DIR/assets/data/dashboard.json" --skip-if-unchanged

# Publish the current write set intact. The store compares against the fetched
# parent on every attempt. Restoring bookkeeping-only output files here would
# put old ages and clocks into a generation pushed for a real sidecar change.
data_plane_failed=0
publish_data_plane() {
  # One entry point, shared with the harness postflights (#328) — identity
  # selection and the publish itself must not drift between the two callers.
  if ! bash ops/publish/publish_generation.sh --join-audit; then
    echo "✗ publish_dashboard: data plane not published or not deployed" >&2
    return 1
  fi
}

publish_data_plane || data_plane_failed=1
exit "$((data_plane_failed || health_failed))"
