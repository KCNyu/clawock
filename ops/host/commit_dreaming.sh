#!/usr/bin/env bash
# The nightly job reviews candidates and updates the two local views.
set -uo pipefail

LIVE=/root/.openclaw/workspace
WS="${DREAMING_WORKSPACE:-$LIVE}"
STORE="${SHARED_MEMORY_DIR:-$HOME/.shared-memory}"
# The cron PATH has no node and no pnpm prefix. The model review and intake
# shells run the OpenClaw CLI; give them the same prefix the gateway uses.
export PATH="/root/.local/share/pnpm:/root/.local/bin:/usr/local/bin:$PATH"
DREAMING_CODE_DIR="${DREAMING_CODE_DIR:-$WS/ops/host}"
cd "$WS" || exit 1
review_day=$(TZ=Asia/Hong_Kong date +%F)
failures=0
status=ok
# Serialize the upkeep wrapper including its final, counts-only receipt.
mkdir -p memory/.dreams || exit 1
exec 9>memory/.dreams/nightly-review.lock || exit 1
flock -n 9 || exit 1
record_health() {
  python3 "$DREAMING_CODE_DIR/record_dreaming_health.py" "$WS" "$STORE" "$review_day" "$status" "$failures"
}

if [ "${DREAMING_REVIEW_PAUSED:-0}" = 1 ]; then
  echo "dreaming-review: paused"
  status=paused
  record_health
  exit $?
fi
if [ "$(pwd -P)" = "$LIVE" ]; then
  hour=$(TZ=Asia/Hong_Kong date +%-H)
  if [ "$hour" -lt 3 ] || [ "$hour" -ge 6 ]; then
    echo "dreaming-review: outside the 03:00–06:00 HKT maintenance window"
    # An ad hoc late invocation must not overwrite the scheduled receipt.
    exit 1
  fi
fi

export MEMCTL_AGENT="${MEMCTL_AGENT:-rick}"

MEMORY_OK=1
DREAMS_OK=1
if ! python3 "$DREAMING_CODE_DIR/review_dreams.py" --workspace "$WS" --store "$STORE"; then
  echo "$(date -Is) dreaming-review: DREAMS review failed; DREAMS.md needs review"
  DREAMS_OK=0
fi
if [ "$DREAMS_OK" = 1 ] && ! timeout 600 python3 "$DREAMING_CODE_DIR/review_narrative_llm.py" --workspace "$WS" --store "$STORE"; then
  echo "$(date -Is) dreaming-review: narrative model review failed; sources stay private"
  DREAMS_OK=0
fi
if [ "$DREAMS_OK" = 1 ] && ! python3 "$DREAMING_CODE_DIR/review_dreams.py" --workspace "$WS" --store "$STORE" --check; then
  echo "$(date -Is) dreaming-review: DREAMS check failed; DREAMS.md needs review"
  DREAMS_OK=0
fi

# Dispatch/task intake: a model distils the queued kcn words and task outcomes.
# Fail-soft: an unreachable model leaves the raw items private for the next run.
MEMORY_KIT="${SHARED_MEMORY_SKILL_DIR:-$HOME/.agents/skills/shared-memory}"
if [ -r "$MEMORY_KIT/scripts/recall.py" ]; then
  python3 "$MEMORY_KIT/scripts/recall.py" stats --write >/dev/null ||
    echo "$(date -Is) dreaming-review: recall statistics unavailable"
fi
if [ -r "$MEMORY_KIT/scripts/intake.py" ]; then
  # Direct chat is a source even when the dreaming score ranked nothing: queue the
  # user lines from yesterday's and today's private corpus, then distil everything.
  for day in "$(date -d yesterday +%F)" "$(date +%F)"; do
    if ! timeout 60 python3 "$MEMORY_KIT/scripts/intake.py" capture-chat \
      --date "$day" --workspace "$WS" >/dev/null; then
      echo "$(date -Is) dreaming-review: direct-chat capture failed for $day" >&2
    fi
  done
  if ! timeout 900 python3 "$MEMORY_KIT/scripts/intake.py" --store "$STORE" \
      --repo "$WS" run --limit "${MEMORY_INTAKE_LIMIT:-40}"; then
    echo "$(date -Is) dreaming-review: memory intake failed; raw items stay queued"
    failures=$((failures + 1))
  fi
fi

# The missing reviewer: the deterministic gate only approves an exact hash-bound
# receipt. This model writes one for clean candidates; failures leave them pending.
if ! timeout 600 python3 "$DREAMING_CODE_DIR/review_dreaming_llm.py" --workspace "$WS" --store "$STORE"; then
  echo "$(date -Is) dreaming-review: model review failed; candidates stay pending"
  failures=$((failures + 1))
fi

# MEMORY: reviewed candidates -> public store topics -> regenerated MEMORY.md.
# promote_dreaming.py snapshots the store, writes only approved candidates, runs
# verify/doctor, and restores the previous projection if generation fails.
if ! python3 "$DREAMING_CODE_DIR/promote_dreaming.py" --workspace "$WS" --store "$STORE"; then
  echo "$(date -Is) dreaming-review: MEMORY promotion failed at the step above; MEMORY.md left at its previous version"
  MEMORY_OK=0
fi
if [ "$MEMORY_OK" = 1 ] && ! python3 "$DREAMING_CODE_DIR/review_dreaming.py" --workspace "$WS" --check; then
  echo "$(date -Is) dreaming-review: MEMORY check failed; MEMORY.md needs review"
  MEMORY_OK=0
fi

# Historical memory consolidation: judge fresh duplicate/retirement candidates with
# MEMORY_LLM_MODEL, execute bounded private merges/archives via memory.py (receipt-first),
# and trigger vector index rebuild under the shared store lock. Kept inside this script's
# single failure boundary so DREAMS.md and MEMORY.md stay isolated.
if [ -r "$MEMORY_KIT/scripts/consolidate.py" ]; then
  if ! timeout 600 env MEMCTL_AGENT="${CONSOLIDATE_AGENT:-memory-consolidate}" \
      python3 "$MEMORY_KIT/scripts/consolidate.py" \
      --store "$STORE" --workspace "$WS" --refresh-candidates \
      --reindex-cmd "bash $DREAMING_CODE_DIR/rebuild_memory_index.sh"; then
    echo "$(date -Is) dreaming-review: historical consolidation or index rebuild failed"
    failures=$((failures + 1))
  fi
fi

printf 'dreaming-review: local check results MEMORY_OK=%s DREAMS_OK=%s\n' "$MEMORY_OK" "$DREAMS_OK"
failures=$((failures + 2 - MEMORY_OK - DREAMS_OK))
if [ "$failures" -gt 0 ]; then
  status=failed
fi
record_health || exit 1
[ "$status" = ok ]
