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

REPO="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WS="${CLAWOCK_WORKSPACE:-$REPO}"
LOCK="/tmp/dashboard_publish.lock"
# A materialized copy of the published generation for build recovery.
PREVIOUS_DIR="$WS/.data-plane.cache"
cd "$REPO"

health_failed=0
publication_trigger=scheduled
python_bin=${CLAWOCK_PUBLISH_PYTHON:-python3}
export PYTHONPATH="$REPO/src${PYTHONPATH:+:$PYTHONPATH}"
cli=(/root/.local/bin/clawock)
outcomes=(/root/.local/bin/clawock-workflow-outcomes)
lock_args=(-n)
publish_args=(--join-audit)
if [ "${1:-}" = --immediate ]; then
  shift
  publication_trigger=immediate
  publish_args=("$@")
  if [ -n "${CLAWOCK_PUBLISH_PYTHON:-}" ]; then
    cli=("$python_bin" -m clawock)
    outcomes=("$python_bin" -m clawock.automation.workflow_outcomes)
  fi
else
  if [ "$#" -ne 0 ]; then
    echo "usage: publish_dashboard.sh [--immediate [--brief PATH]]" >&2
    exit 2
  fi
  minute=$(TZ=Asia/Hong_Kong date +%H:%M)
  case "$minute" in
    *:00|*:20|*:40)
      if ! (
        /root/.local/bin/clawock-cron-heartbeat --publish &&
        "${outcomes[@]}" --publish &&
        "$python_bin" ops/publish/cron_receipts.py
      ); then
        health_failed=1
      fi
      if ! "$python_bin" ops/host/report_due_method_trials.py; then
        echo "publish_dashboard: expired method trial report failed; will retry next tick" >&2
      fi
      ;;
  esac

  # HK morning and afternoon, and the US before and after Hong Kong midnight.
  # Each window has its own half-hour phase. Slots recover updates without a message.
  case "$minute" in
    10:10|10:40|11:10|11:40|14:08|14:38|15:08|15:38|23:25|23:55|0[0-2]:08|0[0-2]:38) ;;
    *) exit "$health_failed" ;;
  esac
fi

read -r lock_wait fetch_budget build_budget map_budget < <("$python_bin" -c '
from clawock import run_budgets as limits
print(limits.DASHBOARD_LOCK_WAIT_SECONDS, limits.DASHBOARD_FETCH_TIMEOUT_SECONDS,
      limits.DASHBOARD_BUILD_TIMEOUT_SECONDS, limits.DECISION_MAP_TIMEOUT_SECONDS)
')
deadline=(timeout)
if [ "$publication_trigger" = immediate ]; then
  lock_args=(-w "$lock_wait" -E 75)
else
  # Release the scheduled recovery lock even if a worker ignores TERM.
  deadline=(timeout --kill-after=5s)
fi
fetch_timeout=("${deadline[@]}" "$fetch_budget")
build_timeout=("${deadline[@]}" "$build_budget")
map_timeout=("${deadline[@]}" "$map_budget")

# Hold the same lock for recovery, build and push. A scheduled tick may yield.
exec 9>"$LOCK"
lock_status=0
flock "${lock_args[@]}" 9 || lock_status=$?
if [ "$lock_status" != 0 ]; then
  echo "publish_dashboard: another build holds the lock" >&2
  if [ "${lock_args[0]}" = -n ]; then
    exit "$health_failed"
  fi
  exit "$lock_status"
fi

if [ "$publication_trigger" = scheduled ]; then
  if "$python_bin" -c '
import sys
from pathlib import Path
from clawock.harness._harness_common import recently_published_immediate_dashboard

sys.exit(0 if recently_published_immediate_dashboard(Path(sys.argv[1])) else 1)
' "$WS"; then
    echo "publish_dashboard: recent immediate publication covers this recovery tick"
    exit "$health_failed"
  fi
  "${fetch_timeout[@]}" git fetch -q origin master data-plane || true
  "${build_timeout[@]}" git merge -q --ff-only origin/master 2>/dev/null || true
fi

# Failure here leaves the build without a fresh recovery source. The store
# still fetches and compares its own parent before deciding whether to publish.
_now_ms() {
  local raw="${EPOCHREALTIME:-}"
  if [ -n "$raw" ]; then
    local sec="${raw%%.*}" frac="${raw#*.}"
    printf '%s%s\n' "$sec" "${frac:0:3}"
  else
    printf '%d\n' $(( SECONDS * 1000 ))
  fi
}
t_total_0=$(_now_ms)
t_fetch_0=$(_now_ms)
sync_scan_sidecars=()
if [ "${CLAWOCK_DATA_PLANE_ONLY:-}" = 1 ]; then
  sync_scan_sidecars=(--sync-scan-sidecars "$WS")
fi
if ! "${fetch_timeout[@]}" "$python_bin" ops/pages/fetch_data_plane.py --into "$PREVIOUS_DIR" "${sync_scan_sidecars[@]}"; then
  echo "⚠ publish_dashboard: could not read the published generation — this tick" >&2
  echo "  builds workspace-only and may republish without a real change" >&2
fi
fetch_ms=$(( $(_now_ms) - t_fetch_0 ))

# Preserve the last real build/push verdict for the independent receipt uploader.
# Record it under the same lock as the build and publication.
mkdir -p "$WS/logs"
output=$(mktemp "$WS/logs/.dashboard-publish.XXXXXX")
build_status=0
publish_status=none
outcomes_ms=0
build_ms=0
map_ms=0
publish_ms=0

# Capture the newest workflow evidence for the generation being built.
t_outcomes_0=$(_now_ms)
if "${outcomes[@]}" --publish >"$output" 2>&1; then
  outcomes_ms=$(( $(_now_ms) - t_outcomes_0 ))
  # Decision-map diagnostics are best effort and read only inputs the build
  # does not write. Build it beside dashboard-build into a temporary path and
  # swap it in only when both succeed, so a failed build publishes/leaves the
  # previous map exactly as before while the two cheap views overlap.
  mkdir -p "$WS/assets/data"
  map_output=$(mktemp "$WS/logs/.decision-map-out.XXXXXX")
  map_meta=$(mktemp "$WS/logs/.decision-map-meta.XXXXXX")
  map_tmp=$(mktemp "$WS/assets/data/.decision-map.XXXXXX")
  map_pid=""
  t_map_0=$(_now_ms)
  (
    if "${map_timeout[@]}" "${cli[@]}" decision-map --out "$map_tmp" >"$map_output" 2>&1; then
      rc=0
    else
      rc=$?
    fi
    printf '%s %s\n' "$rc" "$(( $(_now_ms) - t_map_0 ))" >"$map_meta"
  ) &
  map_pid=$!
  t_build_0=$(_now_ms)
  "${build_timeout[@]}" "${cli[@]}" dashboard-build --previous "$PREVIOUS_DIR/assets/data/dashboard.json" --skip-if-unchanged >>"$output" 2>&1 || build_status=$?
  build_ms=$(( $(_now_ms) - t_build_0 ))
  wait "$map_pid" || true
  map_pid=""
  map_rc=1
  map_elapsed=0
  if [ -s "$map_meta" ]; then
    read -r map_rc map_elapsed <"$map_meta" || true
  fi
  map_ms=$map_elapsed
  cat "$map_output" >>"$output"
  if [ "$map_rc" != 0 ]; then
    echo "warn: decision-map refresh failed" >>"$output"
  fi
  if [ "$build_status" = 0 ] && [ "$map_rc" = 0 ]; then
    mv -f "$map_tmp" "$WS/assets/data/decision_map.json"
  fi
  rm -f "$map_tmp" "$map_output" "$map_meta"
else
  build_status=$?
  outcomes_ms=$(( $(_now_ms) - t_outcomes_0 ))
fi

if [ "$build_status" = 0 ]; then
  publish_status=0
  t_pub_0=$(_now_ms)
  bash ops/publish/publish_generation.sh "${publish_args[@]}" >>"$output" 2>&1 || publish_status=$?
  publish_ms=$(( $(_now_ms) - t_pub_0 ))
fi
total_ms=$(( $(_now_ms) - t_total_0 ))

"$python_bin" -c '
import sys
from pathlib import Path
from clawock.harness._harness_common import _record_dashboard_build

build, publish, output, workspace, trigger, f_ms, o_ms, b_ms, m_ms, p_ms, t_ms = sys.argv[1:]
text = Path(output).read_text(errors="replace")
timings = {
    "fetch_data_plane": round(int(f_ms) / 1000.0, 3),
    "workflow_outcomes": round(int(o_ms) / 1000.0, 3),
    "dashboard_build": round(int(b_ms) / 1000.0, 3),
    "decision_map": round(int(m_ms) / 1000.0, 3),
    "publish_generation": round(int(p_ms) / 1000.0, 3),
    "total": round(int(t_ms) / 1000.0, 3),
    "skipped": "skipping rebuild" in text,
}
_record_dashboard_build(build == "0", None if publish == "none" else publish == "0",
                        text, Path(workspace),
                        timings=timings,
                        publication_trigger=trigger)
' "$build_status" "$publish_status" "$output" "$WS" "$publication_trigger" \
  "$fetch_ms" "$outcomes_ms" "$build_ms" "$map_ms" "$publish_ms" "$total_ms" || health_failed=1
cat "$output"
rm -f "$output"
if [ "$build_status" != 0 ] || [ "$publish_status" != 0 ] || [ "$health_failed" != 0 ]; then
  exit 1
fi
