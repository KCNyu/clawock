#!/usr/bin/env bash
# Audit the current desk and publish the verified inputs for both off-host reports.
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo"
# shellcheck source=ops/publish/publish_identity.sh
. "$repo/ops/publish/publish_identity.sh"

options=()
case "$(TZ=Asia/Hong_Kong date '+%u %H:%M')" in
  [1-5]' 09:20') options+=(--join-dashboard) ;;
esac
if python3 "$repo/ops/publish/offhost_inputs.py" publish --repo "$repo" --remote "${PUBLISH_REMOTE:-origin}" "${options[@]}"; then
  exit 0
fi

# The cron sends a short failure notice to the configured desk Telegram route.
# Keep the raw book and the local diagnostic on the host.
PYTHONPATH="$repo/src" python3 - <<'PY'
from clawock.harness._watchdog_common import cosend_telegram

cosend_telegram("⚠️ clawock 账本审计或 data-plane 发布失败，请查看本机审计日志。", "portfolio-data-audit")
PY
exit 1
