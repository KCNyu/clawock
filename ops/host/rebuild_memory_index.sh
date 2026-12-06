#!/usr/bin/env bash
# rebuild_memory_index.sh — repo-owned wrapper that rebuilds the shared-memory vector view
# and OpenClaw embedding index under the shared store write lock so index-view never sees a
# half-written store, then delegates to the host's refresh_index.py (which holds the vector
# refresh lock and verifies chunk coverage). Fails visibly (non-zero) on any error.
set -euo pipefail

STORE="${SHARED_MEMORY_DIR:-$HOME/.shared-memory}"
SKILL_DIR="${SHARED_MEMORY_SKILL_DIR:-$HOME/.agents/skills/shared-memory}"
MEMCTL="${SHARED_MEMORY_MEMCTL:-$SKILL_DIR/scripts/memctl}"
REFRESH_SCRIPT="${SHARED_MEMORY_REFRESH_INDEX:-/root/tools/private-desk/refresh_index.py}"
LOCK_FILE="$STORE/.shared-memory.lock"

export PATH="/root/.local/share/pnpm:/root/.local/bin:/usr/local/bin:$PATH"

[ -d "$STORE" ] || { echo "rebuild_memory_index: store not found: $STORE" >&2; exit 1; }
[ -f "$MEMCTL" ] || { echo "rebuild_memory_index: memctl not found: $MEMCTL" >&2; exit 1; }

# Acquire the shared store write lock while staging index-view so concurrent memory.py /
# intake.py / consolidate.py writers cannot leave a half-written topic in the vector view.
exec 8>>"$LOCK_FILE"
flock -x 8

if [ -f "$REFRESH_SCRIPT" ]; then
  # refresh_index.py acquires desk-vector-refresh.lock, runs memctl index-view,
  # reindexes OpenClaw's vector sqlite, runs memctl index-view --check, and writes chunks.json.
  python3 "$REFRESH_SCRIPT" "$@"
else
  # Fallback for isolated/test environments without the host's private-desk script:
  # still update and verify the real-file vector view cleanly under the store lock.
  python3 "$MEMCTL" index-view
  python3 "$MEMCTL" index-view --check
fi
