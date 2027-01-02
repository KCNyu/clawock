#!/usr/bin/env bash
# Runner for dispatch.sh, executed inside a transient systemd unit.
# Built from the 2026-09-14 overnight one-shot runners and Codex's review of them
# (/root/scratch/codex-followup-20260914/report-codex-review-oneshot.md):
#   - locks never bypassed; lock timeout is BLOCKED, not success
#   - one absolute deadline covers the whole run (lock wait, attempts, retry sleeps)
#   - success/quota decided from the CLI's structured result / final error line,
#     never by grepping tool output
#   - retries preserve the session; automatic quota resumes have a separate budget
#   - the runner owns a machine-readable result.env; the model's STATUS line is reported
#     separately (process success != task success)
#   - notification text is redacted and never includes raw tool logs
#   - `dispatch.sh append` drops instructions into $DIR/inbox; they reach the same session
#     (2026-09-17: tasks were being cancelled just to change their instructions, losing the work)
#   - the agent lock is taken in queue order, decided by the versioned task_queue_ops.py
#     (`head <agent>`): priority set from the dsh chip, patrol always last, no starvation;
#     a quota wait releases the lock and re-queues (kcn 2026-09-26, interactive-task-queue)
#   - $DIR/override.env (written only by task_queue_ops.py) changes MODEL/EFFORT for the next attempt,
#     and DEADLINE_EPOCH/MAX_ATTEMPTS/QUOTA_RESUMES at the next lock poll or attempt (api 3)
#   - after every attempt and at the end, task_queue_ops.py `usage` puts the task's tokens and
#     their API-price estimate into result.env (TOKENS_*, COST_USD)
set -uo pipefail
# What this runner publishes and honours; task_queue_ops.py refuses priority/model changes for a
# task whose result.env carries an older RUNNER_API (its runner cannot apply them), and budget
# changes (deadline, attempts, resumes) below api 3. Api 4 writes attempt<N>.env when run N
# launches its CLI and when it returns, so a brief tells an append taken by a run that never
# started from a delivered one; dispatch.sh names the runner api when it refuses an append.
# Api 5 adds the machine-readable mandate and the NEEDS/STAGE/ATTENTION fields the task chip
# reads. ATTENTION no longer gates the end notice (docs/architecture/task-queue.md § Mandate
# and § The end notice). Api 6 records the optional ask question object (RECEIPT/QUESTION;
# docs/architecture/task-queue.md § Questions). Api 7 adds the `later` wait: a DONE report can
# ask to be woken at a future time; the runner releases the agent lock and keeps the session
# lock, then resumes the same session (docs/architecture/task-queue.md § Later waits).
RUNNER_API=7

DIR="$1"
# shellcheck disable=SC1091
. "$DIR/meta.env"

# The mandate is created by dispatch.sh before this unit starts. Export its path so host scripts
# launched by the task (refresh_live.sh, restart_gateway.sh) check the same file. Old tasks have
# none: the guard reports legacy and proceeds.
AGENT_DISPATCH_MANDATE=""
[ ! -r "$DIR/mandate.json" ] || AGENT_DISPATCH_MANDATE="$DIR/mandate.json"
export AGENT_DISPATCH_MANDATE

export TZ=Asia/Shanghai HOME=/root
# AGENT_DISPATCH_PATH_PREFIX: test seam for fake CLIs. systemd-run does not pass the
# caller's environment, so dispatched tasks never see it.
export PATH="${AGENT_DISPATCH_PATH_PREFIX:+$AGENT_DISPATCH_PATH_PREFIX:}/root/.local/bin:/root/.local/share/pnpm:/root/.nvm/versions/node/v24.22.2/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# Trust boundary: there is NO sandbox. Tasks run as root in an unconfined systemd unit,
# claude with --dangerously-skip-permissions and codex with
# --dangerously-bypass-approvals-and-sandbox — the same yolo setup kcn uses interactively
# on this dedicated host. IS_SANDBOX=1 only makes claude accept skip-permissions as root.
export IS_SANDBOX=1
# Dispatched agents see the agent-dispatch skill too. dispatch.sh refuses to start a task while
# this is set: verify-wait-codex handed its own `sleep 150` to a new task and reported DONE
# (2026-09-15).
export AGENT_DISPATCH_TASK_ID="$ID"
# The dispatched agent's identity. The task id alone was not enough: memory.py fell through
# to `unattributed`, so a legitimate write looked like a bypass to `memctl verify`.
export AGENT_DISPATCH_AGENT="${AGENT:-}"
export MEMCTL_AGENT="${AGENT:-}"
if [ "$MEMCTL_AGENT" = claude ]; then export MEMCTL_AGENT=claude-code; fi
export CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1    # a headless run ends when the model stops
# No `claude --bg`, `claude agents` or on-demand daemon from inside a task, whatever its agent.
# claude 2.1.303 has no daemon service: the first client starts it in its own cgroup, and every
# background session started while it lives (kcn's from SSH included) runs as its child, so a
# daemon started in this unit dies with it at KillMode=control-group (2026-10-20, measured;
# docs/architecture/task-queue.md § Native background sessions). `claude -p` is unaffected.
export CLAUDE_CODE_DISABLE_AGENT_VIEW=1
unset CLAWOCK_WORKSPACE 2>/dev/null || true

# AGENT_DISPATCH_LOCKDIR: test seam, so the fault-injection tests never wait on (or take)
# the slot lock of a real dispatched task.
LOCKDIR="${AGENT_DISPATCH_LOCKDIR:-/root/logs/agent-dispatch}"
# The queue: waiting tasks register as .queue/<agent>/<id>; the entry below decides who is next.
TASKS_DIR=$(dirname "$DIR")
QDIR="$LOCKDIR/.queue/$AGENT"
# Cancellation is durable across unit restarts, including pre-barrier task records.
# Preserve the old session/usage instead of initializing a fresh queued result.
# shellcheck disable=SC1091
previous_state=$( ( [ ! -r "$DIR/result.env" ] || . "$DIR/result.env"; printf '%s' "${STATE:-}" ) )
if [ -e "$DIR/cancel-requested" ] || [ "$previous_state" = cancelled ]; then
  : >>"$DIR/cancel-requested"
  rm -f "${QDIR:?}/${ID:?}"
  if [ -r "$DIR/result.env" ]; then
    sed -e 's/^STATE=.*/STATE=cancelled/' -e 's/^RC=.*/RC=143/' \
      -e "s/^\(WAITING\|WAKE_AT\|SLOT\)=.*/\1=''/" "$DIR/result.env" >"$DIR/.cancel-result.tmp"
    mv -f "$DIR/.cancel-result.tmp" "$DIR/result.env"
  else
    printf "STATE=cancelled\nRC=143\nWAITING=''\nWAKE_AT=''\nSLOT=''\n" >"$DIR/result.env"
  fi
  exit 143
fi
OPS="${AGENT_DISPATCH_OPS:-/root/tools/agent-dispatch/task_queue_ops.py}"
# dispatch.sh runs a per-task snapshot (<task>/runner.sh) and records the installed directory in
# meta.env so helpers still resolve next to the installed runner. Direct invocations (tests) have
# no RUNNER_HELPER_DIR and resolve next to this script.
HELPER_DIR="${RUNNER_HELPER_DIR:-$(dirname "$(readlink -f "$0")")}"
QUEUE_POLL_SEC="${AGENT_DISPATCH_QUEUE_POLL_SEC:-3}"
# More test seams of the same kind: notification config, codex rollouts, claude transcripts.
NOTIFY_CONF="${AGENT_DISPATCH_NOTIFY_CONF:-/root/tools/agent-dispatch/notify.env}"
QUOTA_CMD="${AGENT_DISPATCH_QUOTA_CMD:-node /root/tools/agent-dispatch/quota.mjs}"
WAKE_CMD="${AGENT_DISPATCH_WAKE_CMD:-/root/tools/agent-dispatch/wake-session.py}"
CODEX_HOME_DIR="${CODEX_HOME:-/root/.codex}"
CLAUDE_HOME_DIR="${CLAUDE_CONFIG_DIR:-/root/.claude}"
AGY_CONVERSATIONS="${AGENT_DISPATCH_AGY_CONVERSATIONS:-$HOME/.gemini/antigravity-cli/conversations}"
# dsh's headless profile disables the interactive credential store and reads provider keys from
# the environment (dsh 0.2.1 release notes; a missing key fails the turn with MISSING_CREDENTIAL),
# so an attempt exports the keys the web profile stored here. AGENT_DISPATCH_DSH_CREDENTIALS: test seam.
DSH_CREDENTIALS="${AGENT_DISPATCH_DSH_CREDENTIALS:-/root/.dsh/.credentials.yaml}"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-6}"
QUOTA_RESUMES="${QUOTA_RESUMES:-6}"  # explicit per-task override; 0 disables automatic quota resumes
# Long tasks may span several quota windows. Each resume replays the session and costs tokens.
QUOTA_RESUMES_USED=0
RETRY_WAIT="${RETRY_WAIT:-600}"
MIN_RUN_SEC="${MIN_RUN_SEC:-600}"   # do not start an attempt with less than this left
KILL_MARGIN=70                      # inner timeout -k 60 plus bookkeeping
CONTINUE_PROMPT="继续完成上一轮被中断的同一任务：先检查当前真实状态（git/PR/CI/文件），复用已有产物，不要重复已完成的步骤。结束时按原要求输出 STATUS 行。"
# At most this many attempts of this agent run at once; see acquire_slot. Each agent has its own
# slots (kcn 2026-09-25): a patrol round (opencode) never holds one a claude/codex task needs.
# The numbers live in limits.env so clawock-patrol (which reads the same file) cannot drift from
# the runner that actually takes the slots. Waiting for quota or a retry sleep holds no slot.
. /root/tools/agent-dispatch/limits.env
slots_var=MAX_RUNNING_${AGENT^^} override_var=AGENT_DISPATCH_MAX_RUNNING_${AGENT^^}
AGENT_SLOTS="${!override_var:-${!slots_var:-1}}"
. /root/tools/agent-dispatch/resource-pressure.sh
POLL_SEC="${AGENT_DISPATCH_POLL_SEC:-5}"
INBOX="$DIR/inbox"
# Stalled attempts: stopped once they show no progress for this long, instead of waiting out
# TIMEOUT, which stays long on purpose (real tasks run for hours). See wait_attempt.
# opencode: of 238 patrol attempts the healthy ones printed their first event within 35s (p90,
# slowest 127s) and never went quiet for more than 523s (370 attempts); its tools are capped at
# 10 minutes. First-event limit 300 -> 210 on 2026-10-11: over the 436 October patrol attempts (10-01..10-11)
# that printed anything, the first event came within 92s (p99) and 164s at the latest, while a
# throttled free model prints nothing at all and was waited on for the full 300s 57 times that
# day alone (one per pool model per round, before the round reaches a model that answers). claude/codex give up on a silent API stream themselves well before 30 minutes.
# STALL_TOOL: how long one tool (a command the CLI started) can keep an attempt alive, by
# working or - codex only - by being a command codex is still waiting on; after that only the
# idle limit is left. Bounds a busy leftover (a spinning background job) and a hung command.
# codex runs a command to its end and prints item.started/item.completed around it, so a
# 30-minute idle wait (gh pr checks --watch, sleep) is its tool in flight, not a stall; the 60
# PR CI runs before 2026-09-26 took 308s at most, so 3600s is room for a slow queue. claude's
# and opencode's tools stop at 10 minutes; a process of theirs older than that is a leftover.
# STALL_FIRST_SEC / STALL_IDLE_SEC / STALL_TOOL_SEC override every agent (test seam; 0 disables).
case "$AGENT" in
  opencode) STALL_FIRST=210 STALL_IDLE=900 STALL_TOOL=900 ;;
  # agy 1.5.25 emitted init within 2s on the recorded cold probe; allow slow authentication.
  agy) STALL_FIRST=120 STALL_IDLE=900 STALL_TOOL=1800 ;;
  codex) STALL_FIRST=1800 STALL_IDLE=1800 STALL_TOOL=3600 ;;
  # mcode prints its ExecResult JSON only at the end; there is no progress stream to read yet.
  # Disable the idle/stall detector for this agent and rely on the outer timeout.
  mcode) STALL_FIRST=0 STALL_IDLE=0 STALL_TOOL=3600 ;;
  *) STALL_FIRST=1800 STALL_IDLE=1800 STALL_TOOL=1800 ;;
esac
if [ "$AGENT" = opencode ] && [[ $NAME == patrol-* ]]; then
  STALL_FIRST=150 STALL_IDLE=300 STALL_TOOL=300
  [ "$TIMEOUT" -le 1200 ] || TIMEOUT=1200
fi
STALL_FIRST="${STALL_FIRST_SEC:-$STALL_FIRST}" STALL_IDLE="${STALL_IDLE_SEC:-$STALL_IDLE}" STALL_TOOL="${STALL_TOOL_SEC:-$STALL_TOOL}"
STALL_CHECK_SEC="${STALL_CHECK_SEC:-30}"
MAX_CONSECUTIVE_STALLS="${MAX_CONSECUTIVE_STALLS:-2}"
STALLS=0 CONSECUTIVE_STALLS=0 STALL_NOTE=""

exec >>"$DIR/run.log" 2>&1

# Builtin clock, no subprocess: `systemctl stop` TERMs the whole cgroup, so a `date` forked
# inside on_signal could die first and leave an empty number (cancel vs timeout misjudged,
# review-merge-1514-1515, 2026-09-15).
now() { printf '%(%s)T\n' -1; }
remaining() { echo $(( DEADLINE_EPOCH - $(now) )); }
ts() { printf '%(%F %T)T\n' -1; }

# opencode free models: after a failed attempt the same session continues on the next model of
# MODEL + FALLBACK_MODELS (free tiers rate-limit per model, 2026-09-17). Wraps around.
FALLBACK_MODELS="${FALLBACK_MODELS:-}"
read -r -a MODEL_POOL <<<"$MODEL ${FALLBACK_MODELS//,/ }"
MODEL_IDX=0 CUR_MODEL=$MODEL
BASE_POOL=("${MODEL_POOL[@]}")
FALLBACK_WAIT="${FALLBACK_WAIT:-60}"
[ "${#MODEL_POOL[@]}" -gt 1 ] && MAX_ATTEMPTS=$(( MAX_ATTEMPTS > 2 * ${#MODEL_POOL[@]} ? MAX_ATTEMPTS : 2 * ${#MODEL_POOL[@]} ))
STATE=queued RC="" SESSION="${RESUME:-}" ATTEMPTS=0 OUTCOME="" STARTED=$(ts) FINAL_TEXT="" WAITING="" APPENDS=0
FAILURE_REASON="" STOP_REASON="" POOL_RESET_AT="" FINISHED_EPOCH="" USAGE_START_EPOCH="" RUN_NO=0 LAST_MODEL=$CUR_MODEL
# Only a fresh patrol whose entire pool is silent or quota-refused can skip the second lap.
# Never abandon a resumable task or infer availability from another task's probe.
declare -A COLD_MODELS=()
declare -A LIMITED_MODELS=()
declare -A TIMED_OUT_MODELS=()
POOL_UNAVAILABLE=1 FREE_RESET_AT="" SCAN=full PROBE_EXTENDED=0
if [[ $AGENT == opencode && $NAME == patrol-* && -z $SESSION && -r $DIR/free-pool-selection.json ]]; then
  PROBE_LIMIT=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("probe_limit", 0))' \
    "$DIR/free-pool-selection.json")
  if [[ $PROBE_LIMIT == 1 || $PROBE_LIMIT == 2 ]]; then SCAN=probe; fi
fi
[ -n "$SESSION" ] && POOL_UNAVAILABLE=0
SLOT=""   # set by acquire_slot while this attempt holds a run slot; published in result.env
LATER_USED=0 LATER_MAX="${LATER_MAX:-3}"
# QUEUED_AT: epoch when this task first waited for its agent lock (the queue's order, not dir
# mtime). WAKE_AT: epoch a quota/retry wait ends. NOTIFIED / NOTIFY_FAILED: the legs of the
# latest notification that were delivered / failed, at NOTIFY_AT; readers stop grepping run.log.
QUEUED_AT="" WAKE_AT="" NOTIFIED="" NOTIFY_FAILED="" NOTIFY_AT=""
# Structured end state (runner api 5): NEEDS is the agent's own "does a person have to act?"
# line; ATTENTION folds it with the runner's state for the chip and the needs_person count.
# STAGE is the prototype's stage table: working/queued, working, person/*, idle.
NEEDS="" NEED_SUMMARY="" STAGE="" ATTENTION="" NOTICE="" RESTART=""
# Api 6: the optional receipt block. RECEIPT is none|valid|invalid; QUESTION is open when a
# validated ask was written as question.json (the question itself is not duplicated here).
RECEIPT="" QUESTION=""
META_EFFORT=$EFFORT
TOKENS_IN="" TOKENS_CACHE_W="" TOKENS_CACHE_R="" TOKENS_OUT="" TOKENS_TOTAL="" COST_USD=""
# 1 when the latest update_usage read returned a COST_USD line (even an empty value). Empty
# means that read produced nothing, so a non-empty COST_USD is the previous read's value.
USAGE_READ=""
write_result() {
  local tmp="$DIR/.result.env.tmp" stage="$STAGE" attention="$ATTENTION"
  # A live task's stage is decided by the runner, not by a stale end field from an earlier run.
  case "$STATE" in
    queued) stage="working/queued" attention="" ;;
    running) stage="working" attention="" ;;
  esac
  {
    printf 'AGENT=%q\nQUOTA_RESUMES_USED=%q\nSTALLS=%q\n' "$AGENT" "$QUOTA_RESUMES_USED" "$STALLS"
    printf 'STATE=%q\nRC=%q\nOUTCOME=%q\nSESSION=%q\nATTEMPTS=%q\nAPPENDS=%q\nWAITING=%q\nSLOT=%q\nMODEL_USED=%q\nSTARTED=%q\nUPDATED=%q\n' \
      "$STATE" "$RC" "$OUTCOME" "$SESSION" "$ATTEMPTS" "$APPENDS" "$WAITING" "$SLOT" "$LAST_MODEL" "$STARTED" "$(ts)"
    printf 'NEEDS=%q\nNEED_SUMMARY=%q\nSTAGE=%q\nATTENTION=%q\nNOTICE=%q\nRESTART=%q\nMANDATE_POLICY_VERSION=%q\n' \
      "$NEEDS" "$NEED_SUMMARY" "$stage" "$attention" "$NOTICE" "$RESTART" "${MANDATE_POLICY_VERSION:-}"
    printf 'RECEIPT=%q\nQUESTION=%q\n' "$RECEIPT" "$QUESTION"
    printf 'USAGE_START_EPOCH=%q\n' "$USAGE_START_EPOCH"
    printf 'RUN_NO=%q\nSTOP_REASON=%q\nFINISHED_EPOCH=%q\n' "$RUN_NO" "$STOP_REASON" "$FINISHED_EPOCH"
    printf 'FAILURE_REASON=%q\n' "$FAILURE_REASON"
    printf 'POOL_RESET_AT=%q\n' "$POOL_RESET_AT"
    local result_effort=""
    if [ "$AGENT" = agy ] && [ -n "$LAST_MODEL" ]; then
      case "$LAST_MODEL" in
        *-low) result_effort=low ;;
        *-medium) result_effort=medium ;;
        *-high) result_effort=high ;;
        *-xhigh) result_effort=xhigh ;;
        *) result_effort=default ;;
      esac
    fi
    printf 'EFFORT_USED=%q\nQUEUED_AT=%q\nWAKE_AT=%q\nNOTIFIED=%q\nNOTIFY_FAILED=%q\nNOTIFY_AT=%q\nRUNNER_API=%q\n' \
      "${result_effort:-$EFFORT}" "$QUEUED_AT" "$WAKE_AT" "$NOTIFIED" "$NOTIFY_FAILED" "$NOTIFY_AT" "$RUNNER_API"
    printf 'DEADLINE_EPOCH=%q\nMAX_ATTEMPTS=%q\nQUOTA_RESUMES=%q\nLATER_USED=%q\n' "$DEADLINE_EPOCH" "$MAX_ATTEMPTS" "$QUOTA_RESUMES" "$LATER_USED"
    printf 'INITIAL_MAX_ATTEMPTS=%q\nINITIAL_QUOTA_RESUMES=%q\n' "$META_MAX_ATTEMPTS" "$META_QUOTA_RESUMES"
    printf 'TOKENS_IN=%q\nTOKENS_CACHE_W=%q\nTOKENS_CACHE_R=%q\nTOKENS_OUT=%q\nTOKENS_TOTAL=%q\nCOST_USD=%q\n' \
      "$TOKENS_IN" "$TOKENS_CACHE_W" "$TOKENS_CACHE_R" "$TOKENS_OUT" "$TOKENS_TOTAL" "$COST_USD"
  } >"$tmp" && mv -f "$tmp" "$DIR/result.env"
}

# Read the structured facts out of the model's final report. Only a line STARTING with NEEDS:
# counts, so a sentence that quotes the field does not. A missing line is unknown, never none:
# silence is an explicit report, not something inferred from prose.
classify_finish() {
  NEEDS=$(printf '%s\n' "$FINAL_TEXT" | sed -n 's/^NEEDS:[[:space:]]*//p' | tail -1 | sed 's/[[:space:]]*$//')
  [ "${#NEEDS}" -le 300 ] || NEEDS=${NEEDS:0:300}
  case "${NEEDS,,}" in none|无|无需|无需动作) NEEDS=none ;; esac
  NEED_SUMMARY=$NEEDS
  RESTART=$(printf '%s\n' "$FINAL_TEXT" | sed -n 's/^RESTART:[[:space:]]*//p' | tail -1 | sed 's/[[:space:]]*$//')
  [ "${#RESTART}" -le 300 ] || RESTART=${RESTART:0:300}
  if [ "$STATE" = cancelled ]; then
    ATTENTION=unknown STAGE=ended   # a stop still tells the dispatcher; it just starts no wake turn
  elif [ "$STATE" = ok ] && [ "$NEEDS" = none ]; then
    ATTENTION=none STAGE=idle       # a recorded fact for the chip; the notice still goes out
  elif [ "$STATE" = ok ] && [ -z "$NEEDS" ]; then
    ATTENTION=unknown STAGE=ended   # a clean run that never said; unknown is not none
  elif [ "$STATE" = ok ] || [ "$STATE" = partial ] || [ "$STATE" = unverified ]; then
    ATTENTION=person STAGE=person/review
  else
    ATTENTION=person STAGE=person/blocked
  fi
}

# The optional ```agent-dispatch block is collected only from a task that produced a report
# and did not end by runner error: a cancelled/failed/quota run has no business asking a
# person something. A malformed block changes no business state (no model turn to "fix" it):
# the report is kept, RECEIPT=invalid is recorded, and the ordinary notice still goes out.
# question.json is written by receipt.py; the notice block is its bounded text.
parse_receipt() {
  RECEIPT=none QUESTION="" QUESTION_NOTICE=""
  case "$STATE" in ok|partial|unverified) ;; *) return 0 ;; esac
  [ -s "$DIR/runner-summary.txt" ] || return 0
  local out
  if ! out=$(timeout 10 python3 "$HELPER_DIR/receipt.py" parse --dir "$DIR" --run "$RUN_NO" 2>>"$DIR/run.log"); then
    echo "receipt: parser failed; keeping the report, no question recorded"
    RECEIPT=invalid
    return 0
  fi
  case "$out" in
    *RECEIPT=valid*) RECEIPT=valid QUESTION=open ;;
    *RECEIPT=invalid*) RECEIPT=invalid ;;
    *) RECEIPT=none ;;
  esac
  if [ "$QUESTION" = open ]; then
    # A question is a person decision even when the model also wrote NEEDS: none.
    ATTENTION=person STAGE=person/review
    [ ! -r "$DIR/question-notice.txt" ] || QUESTION_NOTICE=$(cat "$DIR/question-notice.txt")
  fi
  return 0
}

# claude gets its session id before it starts (--session-id), but a transcript exists only once
# claude wrote one; resuming an id without it fails with "No conversation found".
session_exists() {
  [ -n "$SESSION" ] || return 1
  case "$AGENT" in
    claude) compgen -G "$CLAUDE_HOME_DIR/projects/*/$SESSION.jsonl" >/dev/null ;;
    agy) [ -s "$AGY_CONVERSATIONS/$SESSION.db" ] ;;
    *) return 0 ;;
  esac
}

# ---- inbox: `dispatch.sh append` writes inbox/<stamp>-now.md or -queue.md atomically ----
# -now interrupts the running attempt once the session is resumable; -queue waits for the
# attempt to end. Either way the text is delivered to the same session.
inbox_pending() { compgen -G "$INBOX/*.md" | wc -l; }
inbox_has_now() { compgen -G "$INBOX/*-now.md" >/dev/null; }
# The final empty check and append publication share this short lock. A systemd
# unit remains active while usage/notification finishes, after it stops taking work.
inbox_close() {  # [if-empty]: return 1 if another run must consume accepted work
  local pending
  exec 4>"$DIR/inbox.lock"
  flock -x 4
  pending=$(inbox_pending)
  if [ "${1:-}" = if-empty ] && [ "$pending" -gt 0 ] && session_exists; then
    flock -u 4; exec 4>&-; return 1
  fi
  printf 'finishing\n' >"$DIR/.inbox-state.tmp"
  mv -f "$DIR/.inbox-state.tmp" "$DIR/inbox-state"
  flock -u 4; exec 4>&-
}
# attempt<N>.env: STARTED_EPOCH once run N launched its CLI, RC/AKIND once it returned. An append
# whose .run names a run without STARTED_EPOCH was taken but never sent to a model.
RUN_STARTED_EPOCH="" RUN_OPEN=""
run_record() {  # [rc akind]
  {
    printf 'RUN_NO=%q\nKIND=%q\nSTARTED_EPOCH=%q\n' "$RUN_NO" "$NEXT_KIND" "$RUN_STARTED_EPOCH"
    if [[ $AGENT == opencode && $NAME == patrol-* ]]; then
      printf 'MODEL=%q\nRESET_AT=%q\nGENERATED=%q\nSCAN=%q\n' "$CUR_MODEL" "${ATTEMPT_RESET:-}" "${GENERATED:-0}" "$SCAN"
    fi
    [ $# -eq 0 ] || printf 'ENDED_EPOCH=%q\nRC=%q\nAKIND=%q\n' "$(date +%s.%N)" "$1" "$2"
  } >"$DIR/.attempt.env.tmp" && mv -f "$DIR/.attempt.env.tmp" "$DIR/attempt$RUN_NO.env"
  if [ $# -eq 0 ]; then RUN_OPEN=1; else RUN_OPEN=""; fi
}
taken_not_started() {  # appends moved to delivered/ by a run that never launched its CLI
  local f run n=0
  for f in $(compgen -G "$INBOX/delivered/*.md.run"); do
    run=$(cat "$f" 2>/dev/null) || run=""
    { [ -n "$run" ] && grep -q '^STARTED_EPOCH=[0-9]' "$DIR/attempt$run.env" 2>/dev/null; } || n=$((n + 1))
  done
  echo "$n"
}
take_inbox() {  # moves pending messages to inbox/delivered and prints them as one prompt block
  local f any=""
  mkdir -p "$INBOX/delivered"
  for f in $(compgen -G "$INBOX/*.md" | sort); do
    mv -f "$f" "$INBOX/delivered/" || continue
    f="$INBOX/delivered/$(basename "$f")"
    printf '%s\n' "$RUN_NO" >"$f.run"
    any=1
    printf '\n【追加指令 %s】\n%s\n' "$(date -d "@$(stat -c %Y "$f")" '+%m-%d %H:%M')" "$(cat "$f")"
  done
  [ -n "$any" ]
}
APPEND_HEAD="kcn 在任务进行中追加了下面的要求。它们和原任务一起完成；和原任务冲突时以追加的为准。"
APPEND_TAIL="先检查当前真实状态（git/PR/CI/文件），再按调整后的要求继续。原任务的派发约定照旧，结束时照样输出 STATUS 行。"

# ---- override: model/effort for the next attempt ------------------------------------
# $DIR/override.env is written only by task_queue_ops.py (the dsh chip's "switch model"), which
# validates the values per agent. Read before every attempt, so a queued or sleeping task picks
# the change up (meta.env is read once at start and stays the record of what was dispatched).
# Order (kcn 2026-09-26): an explicit override > the fallback pool > the dispatched default. A new
# override model becomes the pool's head for the next attempt; failures after it rotate through
# the rest of the pool exactly like the fallback switch below. Clearing it goes back to MODEL.
# Budgets (api 3): DEADLINE_EPOCH, MAX_ATTEMPTS and QUOTA_RESUMES in override.env (the ops entry's
# `deadline`/`attempts`/`resumes`, which checks the bounds) replace the dispatched values. Read at every
# poll of the lock wait and before every attempt; an absent key goes back to the dispatched value.
# The deadline is enforced here (attempt caps, lock/slot budgets, sleeps), not by the outer timeout,
# which is armed at the dispatch + 72h ceiling so a later deadline can still be honoured.
META_DEADLINE_EPOCH=$DEADLINE_EPOCH META_MAX_ATTEMPTS=$MAX_ATTEMPTS META_QUOTA_RESUMES=$QUOTA_RESUMES
apply_budget() {
  local line od="" oa="" oq=""
  if [ -r "$DIR/override.env" ]; then
    while IFS= read -r line; do
      case "$line" in DEADLINE_EPOCH=*) od=${line#*=} ;; MAX_ATTEMPTS=*) oa=${line#*=} ;; QUOTA_RESUMES=*) oq=${line#*=} ;; esac
    done <"$DIR/override.env"
  fi
  [[ $od =~ ^[0-9]{9,11}$ ]] || od=$META_DEADLINE_EPOCH
  [[ $oa =~ ^[0-9]{1,2}$ ]] && [ "$oa" -ge 1 ] || oa=$META_MAX_ATTEMPTS
  [[ $oq =~ ^[0-9]{1,2}$ ]] || oq=$META_QUOTA_RESUMES
  local changed=""
  [ "$od" != "$DEADLINE_EPOCH" ] && { DEADLINE_EPOCH=$od; DEADLINE=$(date -d "@$od" '+%F %T'); changed=1; echo "---- $(ts) budget: deadline now $DEADLINE"; }
  [ "$oa" != "$MAX_ATTEMPTS" ] && { MAX_ATTEMPTS=$oa; changed=1; echo "---- $(ts) budget: attempts now $MAX_ATTEMPTS"; }
  [ "$oq" != "$QUOTA_RESUMES" ] && { QUOTA_RESUMES=$oq; changed=1; echo "---- $(ts) budget: quota resumes now $QUOTA_RESUMES"; }
  # Published at once: the chip shows what the runner uses, also while it waits.
  [ -z "$changed" ] || write_result
  return 0
}

# Tokens and their API-price estimate, from the agent's own session record (task_queue_ops.py
# `usage`, which also owns the price table). Only digits, a 2-decimal amount or `free` are taken.
update_usage() {  # [timeout seconds]
  local line key val read_ok=""
  USAGE_READ=""
  [ -r "$OPS" ] || return 0
  while IFS= read -r line; do
    if [[ $line =~ ^(TOKENS_IN|TOKENS_CACHE_W|TOKENS_CACHE_R|TOKENS_OUT|TOKENS_TOTAL|COST_USD)=([0-9]*|[0-9]+\.[0-9]{2}|free)$ ]]; then
      key=${BASH_REMATCH[1]} val=${BASH_REMATCH[2]}
      printf -v "$key" '%s' "$val"
      if [ "$key" = COST_USD ]; then read_ok=1; fi
    fi
  done < <(AGENT_DISPATCH_TASKS_DIR="$TASKS_DIR" timeout "${1:-30}" python3 "$OPS" usage "$ID" 2>/dev/null)
  USAGE_READ=$read_ok
  return 0
}

APPLIED_MODEL="" APPLIED_EFFORT=""
apply_override() {
  local line om="" oe="" m pool
  apply_budget
  if [ -r "$DIR/override.env" ]; then
    while IFS= read -r line; do
      case "$line" in MODEL=*) om=${line#MODEL=} ;; EFFORT=*) oe=${line#EFFORT=} ;; esac
    done <"$DIR/override.env"
  fi
  [[ $om =~ ^[A-Za-z0-9._/:@-]*$ ]] || om=""
  [[ $oe =~ ^[a-z]*$ ]] || oe=""
  if [ "$om" != "$APPLIED_MODEL" ]; then
    APPLIED_MODEL=$om
    pool=(); [ -n "$om" ] && pool=("$om")
    for m in "${BASE_POOL[@]}"; do [ "$m" = "$om" ] || pool+=("$m"); done
    MODEL_POOL=("${pool[@]}"); MODEL_IDX=0; CUR_MODEL=${MODEL_POOL[0]}
    echo "---- $(ts) override: model ${om:-cleared}; the next attempt uses $CUR_MODEL"
  fi
  if [ "$oe" != "$APPLIED_EFFORT" ]; then
    APPLIED_EFFORT=$oe; EFFORT=${oe:-$META_EFFORT}
    echo "---- $(ts) override: effort ${oe:-cleared}; the next attempt uses ${EFFORT:-none}"
  fi
}

# ---- run slots: at most AGENT_SLOTS attempts of this agent at once --------------------
# A slot is held only while an attempt runs, not during quota or retry sleeps, and it is
# published as SLOT=<agent>-<n> in result.env. WAITING=slot tells the clawock-patrol supervisor
# that someone is queued for a slot. Lock files are slot-<agent>-<n>.lock (the shared slot-<n>.lock
# of the runners from before 2026-09-25 is no longer probed by anyone since 2026-09-27).
SLOT=""
acquire_slot() {  # <budget seconds>; returns 1 when no slot freed up in time
  local end=$(( $(now) + $1 )) i pressure
  while :; do
    pressure=""
    # Patrol is expendable background work. Recheck even after retry/quota sleeps;
    # waiting for memory holds neither a slot nor an attempt budget.
    case "$ID" in patrol-*) pressure=$(memory_pressure_reason) ;; esac
    if [ -n "$pressure" ]; then
      if [ "$WAITING" != memory ]; then
        WAITING=memory; write_result; echo "$(ts) waiting: $pressure"
      fi
      if [ "$(now)" -ge "$end" ]; then WAITING=""; write_result; return 1; fi
      sleep 15 & CHILD=$!; wait "$CHILD"; CHILD=""
      continue
    fi
    for i in $(seq "$AGENT_SLOTS"); do
      exec 6>"$LOCKDIR/slot-$AGENT-$i.lock"
      if flock -n 6; then
        SLOT=$AGENT-$i
        WAITING=""; write_result; echo "$(ts) got run slot $SLOT"
        return 0
      fi
      exec 6>&-
    done
    if [ "$WAITING" != slot ]; then
      WAITING=slot; write_result; echo "$(ts) waiting for a $AGENT run slot (at most $AGENT_SLOTS running)"
    fi
    if [ "$(now)" -ge "$end" ]; then WAITING=""; write_result; return 1; fi
    sleep 15 & CHILD=$!; wait "$CHILD"; CHILD=""
  done
}
release_slot() { if [ -n "$SLOT" ]; then exec 6>&-; SLOT=""; write_result; fi; }

# clip head|tail <chars>: cut by characters, not bytes, so Chinese text is never split
# mid-character (head -c / tail -c produced broken UTF-8 in WeChat messages).
# Without python3 (the preflight failure path still notifies) fall back to a conservative
# cut of <chars> BYTES — never longer than asked — and let iconv drop the partial character
# at the edge. iconv exits 1 on that partial character; the valid output is still what we want.
clip() {
  if command -v python3 >/dev/null; then
    python3 -c 'import sys
mode, n = sys.argv[1], int(sys.argv[2])
s = sys.stdin.read()
sys.stdout.write(s[:n] if mode == "head" else s[-n:])' "$1" "$2"
  elif [ "$1" = head ]; then
    head -c "$2" | iconv -c -f UTF-8 -t UTF-8 2>/dev/null || true
  else
    tail -c "$2" | iconv -c -f UTF-8 -t UTF-8 2>/dev/null || true
  fi
}

redact() {
  sed -E 's/(token|api[_-]?key|secret|password)=[^[:space:]&"]+/\1=<redacted>/Ig;
          s/(^|[^A-Za-z0-9])(sk|ghp|gho|github_pat|xox[bp])[-_][A-Za-z0-9_-]{12,}/\1<redacted>/g'
}

# Preserve the selected channels and task receipt independently of delivery.
notify() {  # <message> <event> <priority> [per-send timeout override]
  local raw ch seen=" " legs=()
  IFS=, read -r -a raw <<<"${NOTIFY:-}"
  for ch in ${raw[@]+"${raw[@]}"}; do
    ch=${ch//[[:space:]]/}; ch=${ch,,}
    case "$ch" in ""|none) continue ;; esac
    case "$seen" in *" $ch "*) continue ;; esac
    seen="$seen$ch "; legs+=("$ch")
  done
  [ "${#legs[@]}" -gt 0 ] || return 0
  NOTIFIED="" NOTIFY_FAILED="" NOTIFY_AT=$(ts)
  if [ ! -r "$NOTIFY_CONF" ]; then
    echo "notify: $NOTIFY_CONF missing"
    NOTIFY_FAILED=$(IFS=,; echo "${legs[*]}"); write_result; return 0
  fi
  # shellcheck disable=SC1090
  . "$NOTIFY_CONF"
  local msg channels outcome timeout_args=()
  msg=$(printf '%s' "$1" | redact | clip head 900)
  channels=$(IFS=,; echo "${legs[*]}")
  [ -z "${4:-}" ] || timeout_args=(--timeout "$4")
  if outcome=$(printf '%s' "$msg" | env \
      PYTHONPATH="${AGENT_DISPATCH_NOTIFY_SRC:-/root/.openclaw/workspace/src}" \
      NOTIFY_CHANNEL="${NOTIFY_CHANNEL:-}" NOTIFY_TARGET="${NOTIFY_TARGET:-}" \
      TELEGRAM_CHANNEL="${TELEGRAM_CHANNEL:-telegram}" TELEGRAM_TARGET="${TELEGRAM_TARGET:-}" \
      python3 -m clawock.providers.notifications --state "$DIR" --event "$ID:$2" \
      --priority "$3" --channels="$channels" "${timeout_args[@]}"); then
    IFS='|' read -r NOTIFIED NOTIFY_FAILED <<<"$outcome"
  else
    NOTIFY_FAILED=$channels
  fi
  write_result
  return 0
}

# The legs above reach kcn's phone; this gives the OpenClaw session that dispatched the task a
# turn about it, so the assistant there can carry on without waiting for kcn to write
# (kcn 2026-10-12). Once per event, whatever the number of legs: it is called next to notify(),
# never inside its per-leg loop. wake-session.py owns the rules (which sessions, de-duplication,
# batching, the hourly cap, chain depth, the wake.off switch); a task without ORIGIN_SESSION,
# i.e. one not dispatched from a chat turn, stops here. Like notify(), it never changes a
# task's state, and it returns in a second: the turn itself runs in a unit of its own.
# It is handed the notice's headline only: the session gets a pointer to the report, not a
# second copy of the text the WeChat leg just put in the same chat.
wake_origin() {  # <event: end|quota> <notice>
  [ -n "${ORIGIN_SESSION:-}" ] && [ -r "$WAKE_CMD" ] || return 0
  local f; f=$(mktemp "$DIR/.wake.XXXXXX") || return 0
  printf '%s' "${2%%$'\n'*}" | redact | clip head 300 >"$f"
  timeout 15 python3 "$WAKE_CMD" enqueue "$DIR" "$1" "$f" || echo "wake: enqueue failed ($1)"
  rm -f "$f"
  return 0
}

# Structured allowance reading for the finish / quota-wait notices: the JSON document from
# `quota.mjs <agent> --json` (windows/balance/exhausted/recovery_at/reason/read_error fields).
# The document's rendered `line` is logged as `quota |` for run.log; empty for opencode, which
# has no account. Supported agents always get a structured document: a fallback read_error when
# the probe failed or printed something that is not JSON. Bounded below the on_signal budget:
# 20s attempt. The stop handler uses the bounded urgent notification policy.
# MiniMax 2056 errors carry no reset time. Only a fresh, exhausted plan reading
# can schedule a retry; never schedule from a stale or failed reading.
mcode_reset_epoch() {
  [[ "$CUR_MODEL" == minimax/* ]] || return 1
  timeout 12 $QUOTA_CMD mcode --json --refresh 2>/dev/null | python3 -c '
import json, math, sys, time
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
if not isinstance(d, dict) or d.get("status") != "fresh" or d.get("exhausted") is not True:
    sys.exit(1)
ms = d.get("recovery_at_ms")
if not isinstance(ms, (int, float)) or isinstance(ms, bool) or not math.isfinite(ms) or ms <= time.time() * 1000:
    sys.exit(1)
print(int(ms // 1000))'
}

quota_line() {
  local raw line
  case "$AGENT" in
    mcode) [[ "${CUR_MODEL:-$MODEL}" == minimax/* ]] || return 0
      raw=$(timeout 18 $QUOTA_CMD "$AGENT" --json 2>/dev/null | head -1) ;;
    agy|claude|codex|dsh) raw=$(timeout 18 $QUOTA_CMD "$AGENT" --json 2>/dev/null | head -1) ;;
    *) return 0 ;;
  esac
  line=""
  if [ -n "$raw" ] && command -v python3 >/dev/null; then
    line=$(printf '%s' "$raw" | python3 -c '
import json, sys
try:
    doc = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
if not isinstance(doc, dict):
    sys.exit(0)
line = doc.get("line")
if isinstance(line, str) and line.strip():
    sys.stdout.write(line.strip())
    sys.exit(0)
reason = doc.get("reason")
if isinstance(reason, str) and reason.strip():
    sys.stdout.write("额度：" + reason.strip())
    sys.exit(0)
err = doc.get("read_error")
if isinstance(err, dict) and isinstance(err.get("message"), str) and err["message"].strip():
    sys.stdout.write("额度：" + err["message"].strip())
' 2>/dev/null || true)
  fi
  if [ -z "$line" ]; then
    line="额度：未读到（超时或读取脚本失败）"
    raw='{"schema":1,"ok":false,"status":"failed","kind":"quota","reason_code":"unreadable","reason":"未读到（超时或读取脚本失败）","read_error":{"code":"unreadable","message":"未读到（超时或读取脚本失败）"},"windows":[],"exhausted":false,"exhausted_windows":[],"recovery_at":null,"recovery_at_ms":null,"balance":null}'
  fi
  echo "quota | $line" >&2
  printf '%s' "$raw"
}

# Compact the structured `quota_line` JSON for the phone notice without dropping what explains
# it: each window keeps its reset stamp, warning marks and the exhaustion/failure reason come
# from the document's fields (full details still stay in `run.log` via `quota |`). No display
# text is parsed. Budget: bounded so the notice's other sections stay reserved.
compact_quota() {
  local raw=${1:-}
  raw=${raw#$'\n'}
  [ -n "$raw" ] || return 0
  if command -v python3 >/dev/null; then
    python3 -c '
import json, sys

def clean(text, limit):
    return " ".join(str(text).split())[:limit]

def money(value, symbol):
    text = str(value)
    return ("−" if text.startswith("-") else "") + symbol + text.lstrip("-")

raw = sys.argv[1].strip()
try:
    doc = json.loads(raw)
except ValueError:
    doc = None
if not isinstance(doc, dict):
    print("额度 未读到（超时或读取脚本失败）", end="")
    sys.exit(0)

status = doc.get("status")
windows = doc.get("windows") if isinstance(doc.get("windows"), list) else []
balance = doc.get("balance") if isinstance(doc.get("balance"), dict) else None
window_parts = []
for w in windows:
    if not isinstance(w, dict):
        continue
    label = w.get("label")
    pct = w.get("used_pct")
    if not isinstance(label, str) or not label.strip():
        continue
    if not isinstance(pct, (int, float)) or isinstance(pct, bool):
        continue
    warn = "⚠" if w.get("warning") is True else ""
    seg = f"{label} {int(pct)}%{warn}"
    reset = w.get("reset_at")
    if isinstance(reset, str) and reset.strip():
        seg += f"（{clean(reset, 40)} 重置）"
    window_parts.append(seg)

out = ""
if window_parts:
    out = "额度 " + " / ".join(window_parts)
    code = doc.get("reason_code")
    reason = doc.get("reason")
    if code in ("windows_exhausted", "account_unavailable") and isinstance(reason, str) and reason.strip():
        out += " · " + clean(reason, 120)
elif isinstance(balance, dict):
    parts = []
    symbol = balance.get("symbol") if isinstance(balance.get("symbol"), str) else ""
    for key, label in (("total", "余额"), ("granted", "赠金"), ("topped_up", "充值")):
        value = balance.get(key)
        if isinstance(value, str) and value != "":
            parts.append(label + " " + money(value, symbol))
    if balance.get("available") is False:
        reason = doc.get("reason")
        parts.append(clean(reason, 60) if isinstance(reason, str) and reason.strip() else "官方接口判定余额不足")
    if parts:
        out = "额度 " + " · ".join(parts)

if not out:
    reason = doc.get("reason")
    err = doc.get("read_error")
    message = ""
    if isinstance(reason, str) and reason.strip():
        message = reason
    elif isinstance(err, dict) and isinstance(err.get("message"), str) and err["message"].strip():
        message = err["message"]
    out = "额度 " + (clean(message, 140) if message else "未读到（超时或读取脚本失败）")
    print(out[:200], end="")
    sys.exit(0)

if status == "stale" and isinstance(doc.get("stale_minutes"), (int, float)) and not isinstance(doc.get("stale_minutes"), bool):
    minutes = int(doc.get("stale_minutes"))
    out += f"（{minutes} 分钟前的读数；刚才没读到，额度读不到不代表任务异常）"
print(out[:240], end="")
' "$raw"
  else
    printf '额度 %s' "${raw:0:80}"
  fi
}

# Time an exhausted allowance comes back, for the quota-wait sentence, from the structured
# recovery fields (recovery_at, or the reset of the last exhausted window by reset_at_ms).
# Empty when the document has no usable recovery time.
quota_recovery_stamp() {
  local raw=${1:-}
  [ -n "$raw" ] || return 0
  command -v python3 >/dev/null || return 0
  python3 -c '
import json, sys
raw = sys.argv[1].strip()
try:
    doc = json.loads(raw)
except ValueError:
    sys.exit(0)
if not isinstance(doc, dict):
    sys.exit(0)
recovery = doc.get("recovery_at")
if isinstance(recovery, str) and recovery.strip():
    print(recovery.strip(), end="")
    sys.exit(0)
windows = doc.get("windows") if isinstance(doc.get("windows"), list) else []
best = None
for w in windows:
    if not isinstance(w, dict) or w.get("exhausted") is not True:
        continue
    reset = w.get("reset_at")
    if not isinstance(reset, str) or not reset.strip():
        continue
    reset_ms = w.get("reset_at_ms")
    order = reset_ms if isinstance(reset_ms, (int, float)) and not isinstance(reset_ms, bool) else -1
    if best is None or order >= best[0]:
        best = (order, reset.strip())
if best is not None:
    print(best[1], end="")
' "$raw"
}

# Compact API-price estimate for the phone notice's single-line footer. `COST_USD` is an
# estimate from the tokens and model price table, not a bill, and is read after every attempt
# with a bounded timeout. Empty omits it; a value left from an earlier read is marked as such;
# `free` names opencode's free pool; a priced zero still prints.
compact_cost() {  # <1 when the latest usage read returned a COST_USD line>
  local cost=$COST_USD
  if [ "$cost" = free ]; then
    printf '免费'
    return 0
  fi
  [[ $cost =~ ^[0-9]+(\.[0-9]{2})?$ ]] || return 0
  if [ "${1:-}" = 1 ]; then
    printf '约 $%s' "$cost"
  else
    printf '约 $%s(上次)' "$cost"
  fi
}

# Format FINAL_TEXT for plain-text mobile reading (WeChat / Telegram):
# - strips ```agent-dispatch``` machine blocks and standalone STATUS:/NEEDS: lines
#   (actionable NEEDS is surfaced separately near the top of the notice)
# - converts Markdown headings/bold/links/inline-code/tables into clean plain text
# - clips cleanly to <max_chars> from head (reports) or tail (errors) at a line/sentence
#   boundary when possible, marking truncation with "…".
format_notice_body() {  # <head|tail> <max_chars>
  local mode=${1:-head} max_chars=${2:-520}
  if command -v python3 >/dev/null; then
    python3 -c '
import re, sys

mode = sys.argv[1]
max_chars = max(40, int(sys.argv[2]))
text = sys.stdin.read().replace("\r\n", "\n").replace("\r", "\n")

text = re.sub(r"(?m)^[ \t]*(?:[-*>][ \t]*)?(?:\*\*)?LEARNING:(?:\*\*)?.*$", "", text)
text = re.sub(r"(?ms)^[ \t]*```agent-dispatch[ \t]*(?:\n|\Z).*?(?:^[ \t]*```[ \t]*(?:\n|\Z)|\Z)", "", text)

text = re.sub(r"(?m)^[ \t]*EVIDENCE[ \t]+.*$", "", text)

def strip_inline_md(s: str) -> str:
    s = re.sub(r"\[([^\]]*)\]\(([^)]+)\)", lambda m: m.group(1).strip() or m.group(2).strip(), s)
    s = re.sub(r"\*\*([^\n*]+?)\*\*", r"\1", s)
    s = re.sub(r"(?<!\w)__([^\n_]+?)__(?!\w)", r"\1", s)
    s = re.sub(r"`([^`\n]+)`", r"\1", s)
    return s

def is_table_line(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and s.endswith("|") and s.count("|") >= 2

def is_table_sep(line: str) -> bool:
    s = line.strip().strip("|")
    return bool(s) and all(re.fullmatch(r"[\s:-]+", cell) for cell in s.split("|"))

raw_lines = text.split("\n")
out_lines = []
i, n = 0, len(raw_lines)
in_code = False
while i < n:
    line = raw_lines[i]
    stripped = line.strip()

    if re.match(r"^```", stripped):
        in_code = not in_code
        i += 1
        continue

    if in_code:
        out_lines.append(line.rstrip())
        i += 1
        continue

    if re.match(r"^STATUS:[ \t]*(?:DONE|PARTIAL|BLOCKED)[ \t]*$", stripped):
        i += 1
        continue
    if re.match(r"^NEEDS:[ \t]*", stripped):
        i += 1
        continue
    m_restart = re.match(r"^RESTART:[ \t]*(.+?)[ \t]*$", stripped)
    if m_restart:
        out_lines.append("已重启：" + strip_inline_md(m_restart.group(1)))
        i += 1
        continue

    if re.fullmatch(r"[-*_]{3,}", stripped):
        i += 1
        continue

    if is_table_line(line):
        tbl = []
        while i < n and is_table_line(raw_lines[i]):
            tbl.append(raw_lines[i])
            i += 1
        has_header_sep = len(tbl) >= 2 and is_table_sep(tbl[1])
        data_rows = tbl[2:] if has_header_sep else [r for r in tbl if not is_table_sep(r)]
        for row in data_rows:
            if is_table_sep(row):
                continue
            cells = [strip_inline_md(c.strip()) for c in row.strip().strip("|").split("|")]
            cells = [c for c in cells if c]
            if not cells:
                continue
            if len(cells) == 2:
                out_lines.append(f"- {cells[0]}：{cells[1]}")
            else:
                out_lines.append("- " + " · ".join(cells))
        continue

    m_head = re.match(r"^#{1,6}[ \t]+(.+?)[ \t]*#*$", stripped)
    if m_head:
        out_lines.append(strip_inline_md(m_head.group(1)))
        i += 1
        continue

    line_clean = re.sub(r"^[ \t]*[*•][ \t]+", "- ", line.rstrip())
    out_lines.append(strip_inline_md(line_clean))
    i += 1

cleaned = []
blank_run = 0
for ln in out_lines:
    if not ln.strip():
        blank_run += 1
        if blank_run <= 1 and cleaned:
            cleaned.append("")
    else:
        blank_run = 0
        cleaned.append(ln)
while cleaned and not cleaned[-1].strip():
    cleaned.pop()

res = "\n".join(cleaned).strip()
if not res or len(res) <= max_chars:
    sys.stdout.write(res)
    sys.exit(0)

if mode == "tail":
    chunk = res[-(max_chars - 1):]
    nl = chunk.find("\n")
    if 0 < nl <= max(20, len(chunk) // 4):
        chunk = chunk[nl + 1:]
    sys.stdout.write("…" + chunk.lstrip("\n"))
else:
    chunk = res[:max_chars - 1]
    floor = int(len(chunk) * 0.65)
    cut = chunk.rfind("\n")
    if cut >= floor:
        chunk = chunk[:cut]
    else:
        best = -1
        for sep in ("。", "！", "？", "；", ". ", "! ", "? "):
            pos = chunk.rfind(sep)
            if pos >= floor and pos + len(sep) > best:
                best = pos + len(sep)
        if best > 0:
            chunk = chunk[:best]
    sys.stdout.write(chunk.rstrip() + "…")
' "$mode" "$max_chars"
  else
    # No second, weaker redaction policy when the formatter is unavailable.
    cat >/dev/null
    printf '摘要清洗不可用，请在本机查看任务结果。'
  fi
}

finish() {
  local icon status_label learning_note=""
  inbox_close
  classify_finish
  FINISHED_EPOCH=$(date +%s.%N)
  write_result
  printf '%s\n' "$FINAL_TEXT" | redact >"$DIR/.runner-summary.tmp"
  mv -f "$DIR/.runner-summary.tmp" "$DIR/runner-summary.txt"
  # The receipt block is read from the same report the model just returned. A question makes
  # ATTENTION=person even when the model wrote NEEDS: none; publish that before the notice.
  parse_receipt
  write_result
  # Queue the finished task's brief + report for the memory curator. This is the
  # missing path for dispatched dsh/codex/opencode work: dreaming only reads OpenClaw
  # session transcripts, so 41+20+19 issue tasks never reached the store. Fail-soft and
  # detached: the report/notice path must not wait for a model call.
  local intake="${MEMORY_INTAKE_SCRIPT:-$HOME/.agents/skills/shared-memory/scripts/intake.py}"
  if [ -r "$intake" ] && [[ "$NAME" != patrol-* ]]; then
    local capture_result notice_args=()
    [ "$NOTIFY" = none ] || notice_args+=(--notice)
    capture_result=$(timeout 20 python3 "$intake" capture --task-dir "$DIR" --stage outcome \
      "${notice_args[@]}" 2>>"$DIR/memory-intake.log") || capture_result=""
    printf '%s\n' "$capture_result" >>"$DIR/memory-intake.log"
    if [ "$capture_result" = learning-review ]; then
      learning_note="有可复用经验或技能冲突待本机审阅（intake learning list）"
    fi
    systemd-run --unit "agent-dispatch-memory-$ID-outcome-$RUN_NO" --collect --quiet \
      --description "memory outcome $ID" \
      python3 "$intake" run --task "$ID" --limit 1 \
      >>"$DIR/memory-intake.log" 2>&1 || true
  fi
  # Out of the queue and off the lock before the notification: the next task need not wait for it.
  rm -f "${QDIR:?}/${ID:?}" 2>/dev/null
  release_agent_lock
  # Bounded: on the cancel path this shares on_signal's 80s kill-after with the notification.
  update_usage "${FINISH_USAGE_TIMEOUT:-20}"
  case "$STATE" in
    ok) icon="✅"; status_label="已完成" ;;
    partial)
      if [ "$OUTCOME" = BLOCKED ]; then
        icon="⏸️"; status_label="已阻塞"
      else
        icon="⚠️"; status_label="部分完成"
      fi ;;
    unverified) icon="⚠️"; status_label="待核实" ;;
    quota) icon="⏸️"; status_label="额度不足" ;;
    blocked) icon="⏸️"; status_label="已阻塞" ;;
    timeout) icon="⏸️"; status_label="已超时" ;;
    cancelled) icon="⏸️"; status_label="已取消" ;;
    *) icon="❌"; status_label="执行失败" ;;
  esac
  # A claude session id is chosen up front (--session-id); it only exists once claude wrote it.
  session_exists || SESSION=""
  write_result
  printf '%s\n' "$FINAL_TEXT" | tail -n 6 | redact | sed 's/^/final | /'
  # Not delivered: still in the inbox, or taken by a run that was stopped before its CLI started.
  local pending unstarted unstarted_note=""; pending=$(inbox_pending); unstarted=$(taken_not_started)
  [ "$pending" -gt 0 ] && echo "inbox: $pending appended message(s) not delivered"
  if [ "$unstarted" -gt 0 ]; then
    echo "inbox: $unstarted appended message(s) taken by a run that never started; not delivered"
    unstarted_note="（其中 $unstarted 条已取走，但那一轮没启动）"
  fi
  pending=$((pending + unstarted))

  local raw_quota q_short q_recover c_short recovery_note failing_why notes
  raw_quota=$(quota_line)
  q_short=$(compact_quota "$raw_quota")
  q_recover=$(quota_recovery_stamp "$raw_quota")
  c_short=$(compact_cost "$USAGE_READ")
  # Recovery/next-step information stays in the notice even though internal ids and log paths
  # do not: a failed or quota-stopped task says why automatic continuation stopped and how to
  # continue it in the same session.
  case "$STATE" in
    ok|partial|unverified|cancelled)
      if [ -n "$SESSION" ]; then
        recovery_note="可追加指令继续（同一会话续跑）或查日志"
      else
        recovery_note="详情可查日志"
      fi ;;
    *)
      failing_why=""
      case "${STOP_REASON:-${FAILURE_REASON:-}}" in
        attempt_budget) failing_why="已尝试 $ATTEMPTS/$MAX_ATTEMPTS 次" ;;
        consecutive_stalls) failing_why="连续 $CONSECUTIVE_STALLS 次卡死，已停止自动重试并释放 $AGENT 锁" ;;
        retry_after_deadline) failing_why="剩余时间不足，未继续自动重试" ;;
        reset_after_deadline)
          if [ -n "$q_recover" ]; then
            failing_why="额度预计 $q_recover 恢复，超出截止时间，未等待自动续跑"
          else
            failing_why="额度恢复时间超出截止，未等待自动续跑"
          fi ;;
        quota_reset_unknown) failing_why="未读到额度恢复时间，未自动续跑" ;;
        quota_resume_budget) failing_why="已达自动续跑上限 $QUOTA_RESUMES 次" ;;
        no_session) failing_why="首轮遇到额度不足" ;;
        deadline) failing_why="已到截止时间" ;;
        lock_deadline) failing_why="截止前未排到 $AGENT 锁" ;;
        slot_deadline) failing_why="截止前未排到执行槽" ;;
        session_busy) failing_why="会话正被其他派发任务占用" ;;
        missing_dependency) failing_why="缺少运行依赖" ;;
        pool_no_response) failing_why="免费池模型均无响应" ;;
      esac
      if [ -n "$SESSION" ]; then
        recovery_note="${failing_why:+$failing_why；}可追加指令重试（同一会话续跑）或查日志"
      else
        recovery_note="${failing_why:+$failing_why；}未保存会话，需重新派发或查日志"
      fi ;;
  esac
  notes="${learning_note:+$learning_note · }$recovery_note"
  [ -n "$c_short" ] && notes+=" · $c_short"
  [ -n "$q_short" ] && notes+=" · $q_short"

  # Structured phone notice, same skeleton for every event (WeChat/Telegram plain text):
  #   header / 【结论】 / 【需要你处理】 (only when present) / 【等你决定】 / 【备注】
  # The first line also feeds wake_origin (which keeps only that line). Under notify()'s
  # 900-char head clip, reserve every block first and clip only the report summary.
  local head_extra="" question_block="" needs_text="" pending_line=""
  if [ "$QUESTION" = open ]; then
    head_extra=" · 待你决定"
    question_block=${QUESTION_NOTICE%$'\n'}
    while [[ "$question_block" == *$'\n' ]]; do question_block=${question_block%$'\n'}; done
  fi
  if [ -n "$NEEDS" ] && [ "$NEEDS" != none ]; then
    needs_text="$NEEDS"
  fi
  if [ "$pending" -gt 0 ]; then
    pending_line="⚠️ 有 $pending 条追加指令未送达${unstarted_note}，请重发。"
    needs_text="${needs_text:+$needs_text$'\n'}$pending_line"
  fi

  local header="$icon $NAME · $status_label（$AGENT）${head_extra}"
  local body_mode=head summary_chars=520
  case "$STATE" in failed|quota|timeout|cancelled) body_mode=tail ;; esac
  [ "$QUESTION" = open ] && summary_chars=180
  # If the action blocks alone would overflow, keep the full question in
  # result and give an explicit lookup instead of clipping an option mid-line.
  if [ -n "$question_block" ] && (( ${#header} + ${#needs_text} + ${#question_block} + 48 > 880 )); then
    question_block="【等你决定】完整问题和选项见 dispatch.sh result $ID"
  fi
  local overhead=$(( ${#header} + ${#question_block} + ${#needs_text} + ${#notes} + 48 ))
  local avail=$(( 880 - overhead ))
  if [ "$avail" -lt "$summary_chars" ]; then
    summary_chars=$(( avail > 40 ? avail : 0 ))
  fi

  local summary_text=""
  if [ "$summary_chars" -gt 0 ]; then
    summary_text=$(printf '%s\n' "$FINAL_TEXT" | format_notice_body "$body_mode" "$summary_chars")
  fi
  if [ -z "$summary_text" ] && [ "$STATE" = cancelled ]; then
    summary_text="任务已取消。"
  fi

  local notice="$header"
  [ -n "$summary_text" ] && notice+=$'\n\n【结论】\n'"$summary_text"
  [ -n "$needs_text" ] && notice+=$'\n\n【需要你处理】\n'"$needs_text"
  [ -n "$question_block" ] && notice+=$'\n\n'"$question_block"
  [ -n "$notes" ] && notice+=$'\n\n【备注】\n'"$notes"
  # kcn 2026-11-01: every terminal task reports again; a non-cancel task with an origin
  # session also wakes it. The attention gate (#3231) silenced a clean DONE that reported
  # NEEDS: none; he still wants that end notice. OpenClaw mirrors the WeChat leg into this
  # chat, so the context belongs here; the Telegram leg stays a plain notification, and
  # wake_origin gives the session its turn. ATTENTION is still recorded in result.env for the
  # task chip; it just no longer decides whether we speak.
  if [ "$NOTIFY" = none ]; then NOTICE=none; write_result; else NOTICE=attempted; fi
  notify "$notice" end "${FINISH_NOTIFY_PRIORITY:-normal}" "${FINISH_NOTIFY_TIMEOUT:-}"
  # Not for a cancel: somebody stopped the task on purpose, and on_signal's 80s is already spent
  # on the attempt stop, the quota line and the legs.
  [ "$STATE" = cancelled ] || wake_origin end "$notice"
  printf 'terminal\n' >"$DIR/.inbox-state.tmp"
  mv -f "$DIR/.inbox-state.tmp" "$DIR/inbox-state"
  echo "==================== $(ts) $ID end state=$STATE outcome=${OUTCOME:--} rc=${RC:--} ===================="
}

# ---- outer deadline: TERM from timeout/systemctl stop lands here --------------------
CHILD=""
on_signal() {
  if [ -n "$CHILD" ]; then
    kill -TERM "$CHILD" 2>/dev/null
    # Bounded: stopping the attempt plus the notification must fit inside the outer timeout's
    # kill-after (80s). An attempt's `timeout` leads its own process group; KILL that group if
    # the agent ignores TERM.
    local i
    for i in $(seq 20); do kill -0 "$CHILD" 2>/dev/null || break; sleep 1; done
    kill -KILL -- "-$CHILD" 2>/dev/null
    wait "$CHILD" 2>/dev/null
  fi
  [ -z "$RUN_OPEN" ] || run_record 143 stopped
  release_slot  # notifications must not delay a waiting foreground attempt
  # A stopped task waits for nothing. Leaving WAITING=lock/slot/quota behind made a
  # cancelled task read as still queued (2026-09-23 dispatch-default-model-bump).
  WAITING="" WAKE_AT=""
  rm -f "$DIR/later.json" "$DIR/later-prompt.txt"
  if [ -e "$DIR/cancel-requested" ] || [ "$(remaining)" -gt 15 ]; then
    STATE=cancelled STOP_REASON=cancelled
    : >>"$DIR/cancel-requested"
  else
    STATE=timeout STOP_REASON=deadline
  fi
  RC=143
  FINISH_NOTIFY_PRIORITY=urgent FINISH_USAGE_TIMEOUT=8
  finish
  exit 143
}
trap on_signal TERM INT
cancel_guard() {
  [ ! -e "$DIR/cancel-requested" ] || on_signal
}
cancel_guard

if [ "${DISPATCH_WRAPPED:-0}" != 1 ]; then
  left=$(remaining)
  if [ "$left" -le $((MIN_RUN_SEC / 2)) ]; then
    STATE=blocked; RC=75; STOP_REASON=deadline; FINAL_TEXT="截止时间 $DEADLINE 已过或不足，未启动。"; finish; exit 75
  fi
  # -k 80: after TERM (systemctl stop, or this deadline) on_signal needs time to stop the attempt
  # and notify. With -k 5 the cancel of review-merge-1514-1515 was KILLed before its notification
  # went out (2026-09-15). Stays below the unit's TimeoutStopSec=90s.
  # Armed at the dispatch + 72h ceiling, not at the deadline (api 3): the deadline can move later
  # (task_queue_ops.py deadline) and is enforced inside; this timer is the backstop behind it.
  created=$(date -d "$CREATED" +%s 2>/dev/null) || created=0
  ceiling=$(( created + 72 * 3600 ))
  [ "$ceiling" -gt "$DEADLINE_EPOCH" ] || ceiling=$DEADLINE_EPOCH
  # Preserve the runner's cancellation exit (143). Some timeout versions map even
  # an externally delivered TERM to 124 unless this is explicit. Internal deadline
  # handling and the 80s hard-kill backstop remain unchanged.
  exec env DISPATCH_WRAPPED=1 timeout --preserve-status -k 80 "$(( ceiling - $(now) - 10 ))" bash "$0" "$@"
fi

echo "==================== $(ts) $ID start ===================="
echo "agent_slots=$AGENT_SLOTS quota_resumes=$QUOTA_RESUMES stall_first=${STALL_FIRST}s stall_idle=${STALL_IDLE}s stall_tool=${STALL_TOOL}s"
echo "agent=$AGENT model=$MODEL${FALLBACK_MODELS:+ (fallback: $FALLBACK_MODELS)} effort=$EFFORT cwd=$CWD resume=${RESUME:--} deadline=$DEADLINE"
printf 'accepting\n' >"$DIR/.inbox-state.tmp"
mv -f "$DIR/.inbox-state.tmp" "$DIR/inbox-state"
free -m | sed -n '2p'
write_result

need=(timeout flock python3 openclaw "$AGENT")
for b in "${need[@]}"; do
  command -v "$b" >/dev/null || { STATE=failed; RC=127; FAILURE_REASON=missing_dependency; STOP_REASON=missing_dependency; FINAL_TEXT="预检失败：找不到 $b"; finish; exit 127; }
done

# ---- locks: one task per agent at a time, taken in queue order ----------------------
# Waiting here also holds a run slot in practice (the holder is a running attempt) and it
# publishes WAITING=lock, so the patrol supervisor sees a queued foreground task that it
# must give way to. Without this marker that wait was invisible: this task never reached
# acquire_slot, so it never wrote WAITING=slot and patrol kept running its round
# (2026-09-23: a 01:43 claude task sat queued behind a patrol round).
# Queue order (kcn 2026-09-26): the task registers in $QDIR and takes the lock only when
# task_queue_ops.py names it as the head of its agent's queue (priority from the dsh chip, then
# QUEUED_AT; a task that has waited QUEUE_FAIR_WAIT_SEC can no longer be overtaken; patrol last).
# Before that it was a blocking `flock -w`: the kernel picked a waiter, and nothing could be
# reordered. If the entry is missing or fails, a manual task takes the lock whenever it is free
# (the old behaviour); a patrol round still never takes it while a manual task of its agent waits.
queue_head() {
  [ -r "$OPS" ] || return 0
  timeout 10 python3 "$OPS" head "$AGENT" 2>/dev/null
}
manual_waiting() {  # a live registered waiter of this agent that is not a patrol round
  local f pid
  for f in "$QDIR"/*; do
    [ -f "$f" ] || continue
    case "${f##*/}" in patrol-*|"$ID") continue ;; esac
    pid=$(sed -n 's/^PID=//p' "$f")
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && return 0
  done
  return 1
}
LOCK_HELD=""
wait_agent_lock() {  # <budget seconds>: 0 = fd 8 holds the agent lock, 1 = the budget ran out
  local end=$(( $(now) + $1 )) head told="" wait_release="" acquired=""
  [ -n "$QUEUED_AT" ] || QUEUED_AT=$(now)
  mkdir -p "$QDIR"
  printf 'PID=%s\nQUEUED_AT=%s\n' "$$" "$QUEUED_AT" >"$QDIR/.$ID.tmp" && mv -f "$QDIR/.$ID.tmp" "$QDIR/$ID"
  WAITING=lock; write_result
  echo "$(ts) waiting for $AGENT lock (budget ${1}s, queued since $(date -d "@$QUEUED_AT" '+%F %T'))"
  exec 8>"$LOCKDIR/$AGENT.lock"
  while :; do
    # Every caller's budget is "until the deadline leaves MIN_RUN_SEC + KILL_MARGIN"; the deadline
    # may move while this task waits (api 3), so the end is recomputed at every poll.
    apply_budget
    end=$(( DEADLINE_EPOCH - MIN_RUN_SEC - KILL_MARGIN ))
    # Keep the first registration window. Only the contended head waits
    # on the lock itself, bounded by the same poll interval. Revalidate
    # priority after waking, including the manual fallback without ops.
    acquired=""
    if [ -n "$wait_release" ]; then
      flock -w "$QUEUE_POLL_SEC" 8 & CHILD=$!
      if wait "$CHILD"; then acquired=1; fi
      CHILD="" wait_release=""
    else
      sleep "$QUEUE_POLL_SEC" & CHILD=$!; wait "$CHILD"; CHILD=""
    fi
    head=$(queue_head)
    if [[ $ID == patrol-* ]] && manual_waiting; then
      if [ -n "$acquired" ]; then flock -u 8; fi
      [ "$told" = manual ] || { told=manual; echo "$(ts) queue: a manual $AGENT task is waiting; patrol goes last"; }
    elif [ -z "$head" ] || [ "$head" = "$ID" ]; then
      if [ -n "$acquired" ] || flock -n 8; then
        # Someone who outranks this task may have queued since the question above: give way.
        head=$(queue_head)
        if [ -z "$head" ] || [ "$head" = "$ID" ]; then break; fi
        flock -u 8
        echo "$(ts) queue: yielding the $AGENT lock to $head (it goes first by queue order)"
      elif [ -n "$head" ]; then
        wait_release=1
      fi
    else
      if [ -n "$acquired" ]; then flock -u 8; fi
      if [ "$head" != "$told" ]; then
        told=$head; echo "$(ts) queue: $head goes before this task"
      fi
    fi
    if [ "$(now)" -ge "$end" ]; then rm -f "${QDIR:?}/${ID:?}"; WAITING=""; write_result; return 1; fi
  done
  rm -f "${QDIR:?}/${ID:?}"
  printf 'ID=%s\nPID=%s\nSINCE=%s\n' "$ID" "$$" "$(now)" >"$LOCKDIR/.queue/.$AGENT.holder.$ID" \
    && mv -f "$LOCKDIR/.queue/.$AGENT.holder.$ID" "$LOCKDIR/.queue/$AGENT.holder"
  LOCK_HELD=1 WAITING=""; write_result
  echo "$(ts) lock held"
}
release_agent_lock() {
  [ -n "$LOCK_HELD" ] || return 0
  grep -qsx "ID=$ID" "$LOCKDIR/.queue/$AGENT.holder" && rm -f "${LOCKDIR:?}/.queue/${AGENT:?}.holder"
  flock -u 8 2>/dev/null; exec 8>&-
  LOCK_HELD=""
}
# A quota wait of another task of this agent (the account is out): wait for its reset instead of
# spending an attempt, a quota resume and a notification to find out the same. Agent-wide on
# purpose: claude's and codex's limits are per account. Written by the sleeper, never deleted
# early except by an attempt that got through (the quota is evidently back).
QUOTA_HINT="$LOCKDIR/.queue/$AGENT.quota" HINT_UNTIL=""
take_lock() {  # <budget seconds>: 0 = lock held; 1 = out of time (HINT_UNTIL set when a quota wait was the reason)
  local budget=$1 until by
  cancel_guard
  HINT_UNTIL=""
  while :; do
    wait_agent_lock "$budget" || return 1
    until=$(sed -n 's/^UNTIL=//p' "$QUOTA_HINT" 2>/dev/null); by=$(sed -n 's/^BY=//p' "$QUOTA_HINT" 2>/dev/null)
    if ! [[ $until =~ ^[0-9]+$ ]] || [ "$by" = "$ID" ] || [ "$until" -le $(( $(now) + QUEUE_POLL_SEC )) ] \
       || [ "$until" -ge $(( $(now) + 8 * 86400 )) ]; then
      return 0
    fi
    release_agent_lock
    if [ $(( DEADLINE_EPOCH - until )) -lt $(( MIN_RUN_SEC + KILL_MARGIN )) ]; then HINT_UNTIL=$until; return 1; fi
    # Wake a little after the task that hit the quota, so it is back in the queue first.
    until=$(( until + 2 * QUEUE_POLL_SEC ))
    WAITING=quota WAKE_AT=$until; write_result
    echo "---- $(ts) quota: $AGENT is out of quota ($by hit it); waiting without spending an attempt; sleeping until $(date -d "@$until" '+%F %T')"
    sleep "$(( until - $(now) ))" & CHILD=$!; wait "$CHILD"; CHILD=""
    WAKE_AT=""
    cancel_guard
    budget=$(( $(remaining) - MIN_RUN_SEC - KILL_MARGIN )); [ "$budget" -gt 0 ] || budget=0
  done
}
# One writer per session: held from the moment the session is known until the task ends, also
# across a quota wait that has released the agent lock (a resumed copy would write concurrently).
SESSION_LOCKED=""
lock_session() {
  [ -n "$SESSION" ] && [ "$SESSION_LOCKED" != "$SESSION" ] || return 0
  exec 7>"$LOCKDIR/session-$SESSION.lock"
  flock -n 7 || return 1
  SESSION_LOCKED=$SESSION
}
lock_budget=$(( $(remaining) - MIN_RUN_SEC - KILL_MARGIN ))
[ "$lock_budget" -gt 0 ] || lock_budget=0
if ! take_lock "$lock_budget"; then
  STATE=blocked; RC=75; STOP_REASON=lock_deadline; FINAL_TEXT="另一个 $AGENT 委派任务一直占着执行槽，截止前没轮到，未启动。"
  [ -n "$HINT_UNTIL" ] && STATE=quota STOP_REASON=reset_after_deadline FINAL_TEXT="$AGENT 额度到 $(date -d "@$HINT_UNTIL" '+%m-%d %H:%M') 才恢复，截止前轮不到，未启动。"
  finish; exit 75
fi
if ! lock_session; then
  STATE=blocked; RC=75; FAILURE_REASON=session_busy; STOP_REASON=session_busy; FINAL_TEXT="会话 $SESSION 已有别的派发任务在写，拒绝并发续跑。"; finish; exit 75
fi

# ---- helpers ----------------------------------------------------------------------
# Echo the epoch of the reset named in a quota message. Wording from the binaries:
#   claude 2.1.270  "resets 1am (Asia/Shanghai)", beyond 24h "resets Sep 20, 3pm (Asia/Shanghai)",
#                   another year "resets Jan 3, 2027, 1pm (...)"
#   codex 0.154.0   "try again at 1:29 PM." / "try again at Sep 20, 2026 1:29 PM." ("20th" seen too)
# A time without a date means its next occurrence. The date used to be dropped, so a weekly
# reset days away woke the runner the next day (codex token audit B2, 2026-09-15).
# RESET_NOW (epoch) is a test seam.
next_reset_epoch() {
  python3 - "$1" "${2:-Asia/Shanghai}" <<'PY'
import datetime, os, re, sys, zoneinfo
text, tz = sys.argv[1], sys.argv[2]
zm = re.search(r'\(([A-Za-z_]+/[A-Za-z_/+-]+)\)', text)
if zm:
    try:
        zoneinfo.ZoneInfo(zm.group(1))
        tz = zm.group(1)
    except Exception:
        pass
z = zoneinfo.ZoneInfo(tz)
now = datetime.datetime.fromtimestamp(int(os.environ.get('RESET_NOW') or datetime.datetime.now().timestamp()), z)
MONTHS = 'jan feb mar apr may jun jul aug sep oct nov dec'.split()
d = re.search(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,\s*(\d{4})\b)?', text, re.I)
t = re.search(r'(?<![\d:])(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b', text[d.end():] if d else text, re.I)
if not t and not d:
    sys.exit(1)
h, mi = (int(t.group(1)) % 12 + (12 if t.group(3).lower() == 'p' else 0), int(t.group(2) or 0)) if t else (0, 0)
try:
    if d:
        year = int(d.group(3)) if d.group(3) else now.year
        r = datetime.datetime(year, MONTHS.index(d.group(1)[:3].lower()) + 1, int(d.group(2)), h, mi, tzinfo=z)
        if not d.group(3) and r < now - datetime.timedelta(days=1):
            r = r.replace(year=year + 1)
    else:
        r = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if r <= now:
            r += datetime.timedelta(days=1)
except ValueError:
    sys.exit(1)
print(int(r.timestamp()))
PY
}

# Codex rollouts carry each window's exact reset (rate_limits.primary/secondary.resets_at, epoch
# seconds); the message is only minute precision. Echo the latest future reset among the windows
# that are full in the session's newest non-empty sample (the very last one can be all null).
codex_reset_epoch() {
  local f
  f=$(find "$CODEX_HOME_DIR/sessions" -name "rollout-*-$1.jsonl" -newer "$DIR/meta.env" 2>/dev/null | head -1)
  [ -n "$f" ] || return 1
  python3 - "$f" "$(now)" <<'PY'
import json, sys
path, now = sys.argv[1], int(sys.argv[2])
sample = None
for line in open(path, errors='replace'):
    if '"token_count"' not in line:
        continue
    try:
        rl = (json.loads(line).get('payload') or {}).get('rate_limits') or {}
    except ValueError:
        continue
    if rl.get('primary') or rl.get('secondary'):
        sample = rl
resets = [int(w['resets_at']) for w in ((sample or {}).get('primary'), (sample or {}).get('secondary'))
          if w and (w.get('used_percent') or 0) >= 100 and isinstance(w.get('resets_at'), (int, float))]
resets = [r for r in resets if r > now]
if not resets:
    sys.exit(1)
print(max(resets))
PY
}

# `claude -p` labels its transcript entrypoint "sdk-cli", and the interactive /resume list hides
# those, so dispatched sessions could not be found there (2026-09-15). Relabel the finished
# attempt's transcript "cli". This is a Claude Code internal: on 2.1.270 a copy differing only in
# this field was listed. If a later version filters differently the session is just hidden again;
# `claude --resume <id>` opens it either way. Escaped occurrences inside message text never match.
show_in_resume_list() {
  local f
  for f in "$CLAUDE_HOME_DIR"/projects/*/"$1".jsonl; do
    [ -f "$f" ] && grep -qF '"entrypoint":"sdk-cli"' "$f" || continue
    sed 's/"entrypoint":"sdk-cli"/"entrypoint":"cli"/g' "$f" >"$f.relabel" \
      && chmod --reference="$f" "$f.relabel" && mv -f "$f.relabel" "$f"
  done
}

# Session ids appear in the CLI output as soon as it prints them (see wait_attempt).
learn_session() {  # <attempt output>
  case "$AGENT" in
    # -m1 stops at the first matching line, but -o still prints every match on it (an opencode
    # event names its sessionID twice), hence head -1.
    codex) SESSION=$(grep -m1 -o '"type":"thread.started","thread_id":"[^"]*"' "$1" 2>/dev/null | head -1 | sed 's/.*"thread_id":"//; s/"$//') ;;
    opencode) SESSION=$(grep -m1 -o '"sessionID":"[^"]*"' "$1" 2>/dev/null | head -1 | sed 's/.*:"//; s/"$//') ;;
    agy) SESSION=$(python3 "$HELPER_DIR/agy-stream.py" session "$1" 2>/dev/null) ;;
    dsh) SESSION=$(grep -m1 -o '"type":"session","sessionId":"[^"]*"' "$1" 2>/dev/null | head -1 | sed 's/.*"sessionId":"//; s/"$//') ;;
    mcode) SESSION=$(grep -m1 -o '"sessionId":"[^"]*"' "$1" 2>/dev/null | head -1 | sed 's/.*"sessionId":"//; s/"$//') ;;
  esac
}
# ---- stall detection ---------------------------------------------------------------
# 2026-09-24/25 (patrol R179-R186, R199, R202): opencode's free model answered "Rate limit
# exceeded" and opencode retried inside the run without printing anything; the attempt sat
# silent - 0 bytes, or no new event after its last step - until the 5400s timeout. Progress is
# anything a stuck CLI does not produce: new output (claude -p prints only at the end, so its
# transcript counts, subagent files included), or a tool at work: a process the CLI started
# that used CPU or started processes since the last check. An idle leftover (a server left in
# the background, a lazily started helper) does not hide a stall. A tool counts only for its first
# STALL_TOOL seconds, so a leftover that keeps using CPU (or keeps starting processes) cannot hide
# a stall either. codex also counts a command it is still waiting on (codex_waiting). A tool idle
# for longer than the limit is cut off with the attempt, so the limits stay above the agents' own
# 10-minute tool caps.
progress_mark() {  # <attempt output>: changes whenever the attempt wrote something
  # opencode's stderr is its log (--print-logs): startup warnings and retries, not progress.
  if [[ "$AGENT" = opencode || "$AGENT" = agy ]]; then stat -c '%s' "$1" 2>/dev/null; else stat -c '%s' "$1" "${1%.*}.err" 2>/dev/null; fi
  if [ "$AGENT" = claude ] && [ -n "$SESSION" ]; then
    find "$CLAUDE_HOME_DIR"/projects/*/"$SESSION".jsonl "$CLAUDE_HOME_DIR"/projects/*/"$SESSION" \
      -type f -printf '%s %p\n' 2>/dev/null | sort
  fi
}
# <pid> <seconds since start>: "pid:cpu-ticks" of every process under <pid> except those started
# with the attempt (the CLI itself, a wrapper); changes when a tool works or starts another process.
# A tool is the outermost such process and everything under it; once it is STALL_TOOL old none of
# them is listed, and a line "over" says so.
tool_activity() {
  ps -e -o pid=,ppid=,etimes= 2>/dev/null | awk -v root="$1" -v cli="$(( $2 - 3 ))" -v max="$STALL_TOOL" '
    { parent[$1] = $2; age[$1] = $3 }
    END {
      for (p in parent) {
        if (p == root || age[p] >= cli) continue
        top = p
        for (q = parent[p]; q in parent && q != root && q > 1; q = parent[q]) if (age[q] < cli) top = q
        if (q != root) continue
        if (max > 0 && age[top] >= max) { over = 1; continue }
        f = "/proc/" p "/stat"
        if ((getline line < f) > 0) { sub(/.*\) /, "", line); split(line, v, " "); print p ":" v[12] + v[13] }
        close(f)
      }
      if (over) print "over"
    }' | sort
}
# <attempt output>: codex printed item.started for a command and not yet its item.completed.
codex_waiting() {
  [ "$AGENT" = codex ] || return 1
  awk '/"type":"item.started"/ && /"type":"command_execution"/ && match($0, /"id":"[^"]*"/) { open[substr($0, RSTART, RLENGTH)] = 1 }
       /"type":"item.completed"/ && match($0, /"id":"[^"]*"/) { delete open[substr($0, RSTART, RLENGTH)] }
       END { for (i in open) exit 0; exit 1 }' "$1" 2>/dev/null
}

# <attempt log>: the model call of opencode's main agent was refused with a rate limit. opencode
# logs it (--print-logs) and then retries inside the run without printing anything, sleeping as
# long as the server says - until 00:00 UTC once the free tier's daily quota is spent. Over
# 10-03..10-17 (918 such refusals in opencode.log) the retried call never got through except in
# the minutes before 00:00 UTC, so waiting out STALL_FIRST only delays the next model (35 dead
# minutes per round). small=true is the session-title call, which fails on its own.
rate_limited_log() {
  grep -Eq 'message="stream error" .*small=false .*Rate limit exceeded' "$1" 2>/dev/null
}

# Wait for the running attempt. Learns the session id as soon as the CLI prints it, stops the
# attempt when an instruction was appended with -now and the session can be resumed, stops it
# when it stalls (STALLED, STALL_NOTE), and stops an opencode attempt as soon as its model
# call is rate-limited (RATE_LIMITED).
wait_attempt() {  # <attempt output>; sets ARC, INTERRUPTED, STALLED and RATE_LIMITED
  INTERRUPTED="" STALLED="" RATE_LIMITED=""
  local timer finished status
  local i mark last_mark act last_act="" over started quiet limit why wrote="" next_check=0 last_output last_alive
  started=$(now); last_output=$started; last_alive=$started; last_mark=$(progress_mark "$1")
  if [ "$AGENT" = agy ] && [ -s "$1" ]; then wrote=1; fi
  while kill -0 "$CHILD" 2>/dev/null; do
    if [ -z "$SESSION" ]; then
      learn_session "$1"
      [ -n "$SESSION" ] && write_result
    fi
    if [ -z "$INTERRUPTED" ] && inbox_has_now && session_exists; then
      INTERRUPTED=1
      echo "---- $(ts) appended instruction: stopping the attempt to deliver it to session $SESSION"
      kill -TERM "$CHILD" 2>/dev/null
      for i in $(seq 20); do kill -0 "$CHILD" 2>/dev/null || break; sleep 1; done
      kill -KILL -- "-$CHILD" 2>/dev/null
    fi
    if [ -z "$INTERRUPTED$RATE_LIMITED" ] && [ "$AGENT" = opencode ] && rate_limited_log "${1%.*}.err"; then
      RATE_LIMITED=1
      echo "---- $(ts) $CUR_MODEL answered \"Rate limit exceeded\": stopping the attempt instead of waiting out opencode's retry"
      kill -TERM "$CHILD" 2>/dev/null
      for i in $(seq 20); do kill -0 "$CHILD" 2>/dev/null || break; sleep 1; done
      kill -KILL -- "-$CHILD" 2>/dev/null
    fi
    if [ -z "$INTERRUPTED$STALLED$RATE_LIMITED" ] && [ "$STALL_IDLE" -gt 0 ] && [ "$(now)" -ge "$next_check" ]; then
      next_check=$(( $(now) + STALL_CHECK_SEC ))
      mark=$(progress_mark "$1")
      act=$(tool_activity "$CHILD" "$(( $(now) - started ))")
      over=""; [[ $'\n'$act$'\n' == *$'\n'over$'\n'* ]] && { over=1; act=$(grep -vx over <<<"$act" || true); }
      if [ "$mark" != "$last_mark" ]; then
        last_mark=$mark wrote=1 last_output=$(now) last_alive=$(now)
      elif [ -n "$act" ] && [ "$act" != "$last_act" ]; then
        last_alive=$(now)   # the model is waiting on a tool that is working
      elif [ -n "$act" ] && codex_waiting "$1"; then
        last_alive=$(now)   # codex is waiting on a command it started, idle as that may be
      fi
      last_act=$act
      limit=$STALL_IDLE; [ -z "$wrote" ] && limit=$STALL_FIRST
      quiet=$(( $(now) - last_alive ))
      if [ "$limit" -gt 0 ] && [ "$quiet" -ge "$limit" ]; then
        STALLED=1 STALLS=$((STALLS + 1))
        STALL_NOTE="上一轮因 stall 中止：${quiet}s 无有效进展${over:+，检测到工具运行超过 ${STALL_TOOL}s}。先核实结果，不要重放长等待。"
        if [ -n "$wrote" ]; then why="no new output since $(date -d "@$last_output" '+%T') and no tool at work"; else why="no output at all"; fi
        [ -n "$over" ] && why="$why; a tool has run for over ${STALL_TOOL}s"
        echo "---- $(ts) no progress for ${quiet}s ($why; limit ${limit}s): stopping the attempt as stalled"
        write_result
        kill -TERM "$CHILD" 2>/dev/null
        for i in $(seq 20); do kill -0 "$CHILD" 2>/dev/null || break; sleep 1; done
        kill -KILL -- "-$CHILD" 2>/dev/null
      fi
    fi
    # Wake on CLI exit as well as the monitor tick. Keep the actual attempt
    # status (including 127) separate from a wait with no eligible child.
    kill -0 "$CHILD" 2>/dev/null || break
    sleep "$POLL_SEC" &
    timer=$!
    if (( BASH_VERSINFO[0] > 5 || (BASH_VERSINFO[0] == 5 && BASH_VERSINFO[1] >= 1) )); then
      wait -n -p finished "$CHILD" "$timer" 2>/dev/null
      status=$?
      if [ "${finished:-}" = "$CHILD" ]; then
        ARC=$status; CHILD=""
        kill "$timer" 2>/dev/null
        wait "$timer" 2>/dev/null || :
        return 0
      fi
      [ "${finished:-}" = "$timer" ] && continue
    fi
    wait "$timer" 2>/dev/null
  done
  wait "$CHILD"; ARC=$?; CHILD=""
}

# NEXT_KIND says what this attempt sends: task (the prompt), continue (after a failure) or
# append (only the appended instructions). Pending inbox messages ride along with any of them.
NEXT_KIND=task INTERRUPT_NOTE="" RUN_NO=0
# dsh: the attempt's model and effort as a patch overlay for the headless profile (`--patch`).
# MODEL is <provider>/<model> of a dsh route (dispatch.sh checks the shape), e.g.
# deepseek-official/deepseek-flash; an override.env change reaches the next attempt the same way.
dsh_overlay() {  # <file>
  printf -- "- id: agent-default-model\n  name: '@deepseek-ai/dsh-agent-default-model'\n  config:\n    provider: \"%s\"\n    model: \"%s\"\n" \
    "${CUR_MODEL%%/*}" "${CUR_MODEL#*/}" >"$1"
  [ -z "$EFFORT" ] || printf '    reasoningEffort: "%s"\n' "$EFFORT" >>"$1"
}
# dsh: export the stored provider keys (refs: NAME: value) that are not already set. Runs in the
# attempt's subshell only; the values never reach run.log.
dsh_env() {
  [ -r "$DSH_CREDENTIALS" ] || return 0
  eval "$(python3 - "$DSH_CREDENTIALS" <<'PY'
import os, re, shlex, sys
try:
    import yaml
    refs = (yaml.safe_load(open(sys.argv[1])) or {}).get("refs") or {}
except Exception:
    refs = {}
for name, value in refs.items():
    if re.fullmatch(r"[A-Z][A-Z0-9_]*", str(name)) and isinstance(value, str) and value and name not in os.environ:
        print(f"export {name}={shlex.quote(value)}")
PY
)"
}

run_attempt() {  # <cap>; sets ARC, AKIND (ok|quota|rate_limited|error), ATEXT, INTERRUPTED, SESSION when learned
  local cap=$1 alog prompt block="" resumable=""
  [ -n "$USAGE_START_EPOCH" ] || USAGE_START_EPOCH=$(date +%s.%N)
  NO_RESPONSE=0 AGY_RESET="" GENERATED=0 ATTEMPT_RESET=""
  RUN_NO=$((RUN_NO + 1)); alog="$DIR/attempt$RUN_NO" RUN_STARTED_EPOCH=""
  { session_exists || [ -n "${RESUME:-}" ]; } && resumable=1
  if block=$(take_inbox); then
    APPENDS=$(( APPENDS + $(grep -c '^【追加指令' <<<"$block") ))
    echo "---- $(ts) delivering appended instruction(s):"
    printf '%s\n' "$block" | head -n 12 | redact | sed 's/^/     > /'
    block="$APPEND_HEAD
$block

$APPEND_TAIL"
  else
    block=""
  fi
  [ -n "$INTERRUPT_NOTE" ] && block="（你上一步正在做的事被这条追加指令打断了：进程被停止，当时在跑的命令可能没跑完。）
$block"
  INTERRUPT_NOTE=""
  case "$NEXT_KIND" in
    continue) prompt=$CONTINUE_PROMPT ;;
    append) prompt="" ;;
    later) prompt=$(cat "$DIR/later-prompt.txt") ;;
    *) prompt=$(cat "$DIR/prompt.md") ;;
  esac
  # Nothing to resume (the CLI died before it saved a session): send the whole task again.
  [ "$NEXT_KIND" != task ] && [ -z "$resumable" ] && prompt=$(cat "$DIR/prompt.md")
  if [ -n "$block" ]; then prompt="${prompt:+$prompt

}$block"; fi
  if { [ "$NEXT_KIND" = task ] || [ -z "$resumable" ]; } && [ -s "$DIR/worker-memory.md" ]; then
    prompt+=$(cat "$DIR/worker-memory.md")
  fi
  [ -n "$prompt" ] || prompt=$CONTINUE_PROMPT
  # Every launch, including appends and retries that only receive a continuation.
  prompt+="

${STALL_NOTE:+$STALL_NOTE
}【等待约定】禁止长时间前台 sleep、静默 watch 或循环保活。无进展上限 ${STALL_IDLE}s，工具活动最多计 ${STALL_TOOL}s（0 表示相应限制关闭）。短等用有超时的短轮询。
等未来时点或外部回执时，先完成可做的事。剩余 $((LATER_MAX - LATER_USED)) 次 later，最晚 $(date -d "@$((DEADLINE_EPOCH - MIN_RUN_SEC))" --iso-8601=seconds)。若仍需等待却超范围或次数用尽，如实报告缺口，不要报 DONE。
可预约时，报告当前进度，在末两行 NEEDS: none 和 STATUS: DONE 之前单独放以下唯一代码块，替换为带时区的未来时间、复查内容与通过条件，然后结束本轮。runner 自动写 WAITING=later，释放槽和 agent 锁，到点重新排队。不要自己写状态或与 ask 混用。
\`\`\`agent-dispatch
{\"later\":{\"at\":\"YYYY-MM-DDTHH:MM:SS+08:00\",\"about\":\"复查目标与通过条件\",\"key\":\"recheck\"}}
\`\`\`"
  STALL_NOTE=""
  # Serialize the final launch decision with the cancellation marker. The cancel
  # writer releases this lock before signalling; children close it before exec.
  exec 5>"$DIR/.launch.lock"
  flock -x 5
  cancel_guard
  # Past the cancel barrier the CLI starts below; a cancel now stops it instead of preventing it.
  RUN_STARTED_EPOCH=$(date +%s.%N); run_record
  # fd 6 is the run slot: agents and anything they leave running must not keep it locked.
  if [ "$AGENT" = claude ]; then
    local args=(-p --output-format json --model "$CUR_MODEL" --effort "$EFFORT" --dangerously-skip-permissions)
    if [ -n "$resumable" ]; then
      args+=(--resume "$SESSION")
    else
      # Choose the id up front: a cancel or an append then knows the session before claude's
      # final JSON exists (cancelled tasks used to end with no session to resume).
      [ -n "$SESSION" ] || SESSION=$(python3 -c 'import uuid; print(uuid.uuid4())')
      args+=(--session-id "$SESSION")
    fi
    write_result
    ( cd "$CWD" && exec timeout -k 60 "$cap" claude "${args[@]}" "$prompt" </dev/null ) \
      >"$alog.json" 2>"$alog.err" 6>&- 5>&- &
    CHILD=$!; flock -u 5; exec 5>&-; wait_attempt "$alog.json"
    eval "$(python3 - "$alog.json" <<'PY'
import json, re, shlex, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {}
text = d.get('result') or ''
kind = 'ok' if d and not d.get('is_error') and d.get('subtype') == 'success' else 'error'
if re.search(r"hit your (session|usage|weekly) limit|usage limit reached", text, re.I):
    kind = 'quota'
print('AKIND=' + shlex.quote(kind))
print('ATEXT=' + shlex.quote(text))
print('ASESSION=' + shlex.quote(d.get('session_id') or ''))
PY
)"
    [ -n "$ASESSION" ] && SESSION=$ASESSION
    [ "$ARC" -ne 0 ] && [ "$AKIND" = ok ] && AKIND=error
    [ -z "$ATEXT" ] && ATEXT=$(tail -n 5 "$alog.err" 2>/dev/null)
    session_exists && show_in_resume_list "$SESSION"
  elif [ "$AGENT" = opencode ]; then
    # OpenCode v2. Permissions come from ~/.config/opencode/opencode.json ("permission":
    # "allow"; v2 normalizes it to its permissions array).
    # --standalone: one private server per attempt, like v1's one process per attempt. It also
    # keeps an audit or another task from sharing a background service that a later upgrade can
    # leave stale. --print-logs: the log goes to attempt<N>.err (not opencode.log); v2 also writes
    # server info lines there, so it is diagnostic, not the progress signal.
    # A variant is part of the v2 model reference (`provider/model#variant`), not a flag.
    local model=$CUR_MODEL
    [ -n "$EFFORT" ] && model="$model#$EFFORT"
    local args=(--standalone run --format json -m "$model" --print-logs --log-level warn)
    [ -n "$resumable" ] && args+=(-s "$SESSION")
    ( cd "$CWD" && exec timeout -k 60 "$cap" opencode "${args[@]}" -- "$prompt" </dev/null ) \
      >"$alog.jsonl" 2>"$alog.err" 6>&- 5>&- &
    CHILD=$!; flock -u 5; exec 5>&-; wait_attempt "$alog.jsonl"
    # A v2 run exits non-zero on a provider error, unlike v1's exit 0; the `error` events still
    # decide, so a run that wrote text but exited non-zero is not counted as a success.
    eval "$(python3 - "$alog.jsonl" <<'PY'
import json, shlex, sys
session, texts, order, errors = '', {}, [], []
responded = generated = False
free_limit = False
retry_after = ''
for line in open(sys.argv[1], errors='replace'):
    line = line.strip()
    if not line.startswith('{'):
        continue
    try:
        e = json.loads(line)
    except ValueError:
        continue
    session = session or e.get('sessionID') or ''
    # A terminal provider error can carry a sessionID without having run any
    # part of the review. Preserve every other event, even just step_start.
    responded = responded or bool(e.get('type') and e['type'] != 'error')
    part = e.get('part') or {}
    if e.get('type') in ('tool_use', 'tool') or (e.get('type') == 'text' and (part.get('text') or '').strip()):
        generated = True
    if e.get('type') == 'text':
        mid = part.get('messageID') or ''
        if mid not in texts:
            texts[mid] = []
            order.append(mid)
        texts[mid].append(part.get('text') or '')
    elif e.get('type') == 'error':
        err = e.get('error') or {}
        data = err.get('data') or {}
        errors.append(data.get('message') or err.get('message') or err.get('name') or 'error')
        # v2 names a spent free window provider.free-limit and carries the reset as milliseconds.
        # v1 wrote the same refusal to its log and retried silently inside the run.
        blob = json.dumps(err, ensure_ascii=False).lower()
        if (err.get('status') == 429 or err.get('type') == 'provider.free-limit'
                or 'freeusagelimit' in blob or 'free usage limit' in blob):
            free_limit = True
            if isinstance(err.get('retryAfterMs'), (int, float)) and err['retryAfterMs'] > 0:
                retry_after = str(int(err['retryAfterMs']))
print('ASESSION=' + shlex.quote(session))
print('ATEXT=' + shlex.quote('\n'.join(texts[order[-1]]) if order else ''))
print('AERR=' + shlex.quote(errors[-1] if errors else ''))
print('GENERATED=' + ('1' if generated else '0'))
print('NO_RESPONSE=' + ('0' if responded else '1'))
print('AFREE_LIMIT=' + ('1' if free_limit else ''))
print('ARETRY_AFTER_MS=' + shlex.quote(retry_after))
PY
)"
    [ -n "$ASESSION" ] && SESSION=$ASESSION
    # A free-limit error in the JSON stream is the v2 form of v1's silent rate limit: hand the
    # same session to the next pool model at once. Keep its reset so an all-pool outage can tell
    # the supervisor when the window opens instead of probing every hour.
    if [ -n "$AFREE_LIMIT" ]; then
      RATE_LIMITED=1
      if [[ $ARETRY_AFTER_MS =~ ^[1-9][0-9]{0,8}$ ]]; then
        candidate=$(( $(now) + (ARETRY_AFTER_MS + 999) / 1000 ))
        ATTEMPT_RESET=$candidate
        # The free limit is per model, so several refusals report different windows. Keep the
        # earliest: that is the first moment any refused model may answer again. Taking the
        # latest parked patrol for 12 hours (the supervisor's old cap) even though another
        # model's window could have opened earlier.
        if [ -z "$FREE_RESET_AT" ] || [ "$candidate" -lt "$FREE_RESET_AT" ]; then FREE_RESET_AT=$candidate; fi
      fi
    fi
    if [ -n "$RATE_LIMITED" ]; then
      AKIND=rate_limited
      why="Rate limit exceeded"
      [ -n "$AFREE_LIMIT" ] && why="免费额度用尽（v2 free-limit）"
      ATEXT="${ATEXT:+$ATEXT
}$CUR_MODEL: $why（runner 立即换下一个模型）"
    elif [ "$ARC" -eq 0 ] && [ -z "$AERR" ] && [[ $ATEXT =~ [^[:space:]] ]]; then
      AKIND=ok
    else
      AKIND=error; [ -n "$AERR" ] && ATEXT="${ATEXT:+$ATEXT
}$AERR"
      [ -z "$ATEXT" ] && ATEXT=$(tail -n 5 "$alog.err" 2>/dev/null)
      [ -n "$ATEXT" ] || ATEXT="opencode exited without response text"
    fi
  elif [ "$AGENT" = agy ]; then
    # Effort is encoded in the full model ID. agy rejects a separate --effort with that ID.
    local -a args=(--output-format stream-json --model "$CUR_MODEL" --dangerously-skip-permissions
      --log-file "$alog.agy.log")
    [ -z "$resumable" ] || args+=(--conversation "$SESSION")
    (umask 077; printf '%s\n' "$prompt" >"$alog.prompt")
    (
      cd "$CWD" && umask 077 && exec timeout -k 60 "$cap" agy "${args[@]}" --print "$prompt" </dev/null
    ) >"$alog.jsonl" 2>"$alog.err" 6>&- 5>&- &
    CHILD=$!; flock -u 5; exec 5>&-; wait_attempt "$alog.jsonl"
    ASESSION="" AKIND=error ATEXT="agy result parser failed"
    eval "$(python3 "$HELPER_DIR/agy-stream.py" result "$alog.jsonl")"
    if [ -n "$ASESSION" ] && { [ -z "$SESSION" ] || [ "$SESSION" = "$ASESSION" ]; }; then
      SESSION=$ASESSION
    elif [ -n "$ASESSION" ]; then
      AKIND=error ATEXT="agy returned a different conversation ID on resume"
    fi
    if [ "$ARC" -ne 0 ] && [ "$AKIND" = ok ]; then AKIND=error; fi
    if [ "$ARC" -eq 0 ] && [ "$AKIND" != ok ]; then ARC=1; fi
    if [[ "$AKIND" = quota || "$AKIND" = rate_limited ]]; then
      # Gemini (gemini-4/orchestrator) and 3P (claude-5.5) have independent 5h and weekly quota
      # groups; pass --model so quota-reset checks only the active model's own group.
      AGY_RESET=$(timeout 12 python3 "$HELPER_DIR/agy-stream.py" quota-reset --model "$CUR_MODEL" 2>/dev/null)
      if [[ "$AGY_RESET" =~ ^[0-9]+$ ]]; then AKIND=quota; else AGY_RESET=""; fi
    fi
  elif [ "$AGENT" = dsh ]; then
    # `dsh --profile headless`: one task in (stdin), NDJSON events out (--json: session first,
    # then status/thinking/text/tool events, a final message last); exit 0 only when the turn
    # completed, and a failed turn names its error code on stderr and in the turn_end event.
    # Permissions come from the headless profile's patch (defaultPreset: danger-full-access).
    (umask 077; printf '%s' "$prompt" >"$alog.prompt")
    dsh_overlay "$alog.yml"
    local args=(--profile headless --patch "$alog.yml" --json)
    [ -n "$resumable" ] && args+=(--session-id "$SESSION")
    ( cd "$CWD" && dsh_env && exec timeout -k 60 "$cap" dsh "${args[@]}" - <"$alog.prompt" ) \
      >"$alog.jsonl" 2>"$alog.err" 6>&- 5>&- &
    CHILD=$!; flock -u 5; exec 5>&-; wait_attempt "$alog.jsonl"
    eval "$(python3 - "$alog.jsonl" <<'PY'
import json, shlex, sys
session, texts, final, err, code, completed = '', [], None, '', '', False
for line in open(sys.argv[1], errors='replace'):
    line = line.strip()
    if not line.startswith('{'):
        continue
    try:
        e = json.loads(line)
    except ValueError:
        continue
    t = e.get('type')
    if t == 'session':
        session = session or e.get('sessionId') or ''
    elif t == 'text':
        texts.append(e.get('text') or '')
    elif t == 'final':
        final = e.get('text') or ''
    elif t == 'error':   # a usage or startup failure, before or instead of a turn
        err, code = e.get('message') or 'error', ''
    elif t == 'status' and e.get('phase') == 'turn_end':
        reason = e.get('reason') or {}
        completed = reason.get('kind') == 'completed'
        if reason.get('kind') == 'error':
            error = reason.get('error') or {}
            code = error.get('code') or ''
            err = f"{code or 'ERROR'}: {error.get('message') or ''}"
        elif not completed:
            err, code = f"turn ended: {reason.get('kind') or 'unknown'}", ''
text = final if final else (texts[-1] if texts else '')
print('ASESSION=' + shlex.quote(session))
print('ATEXT=' + shlex.quote(text))
print('AERR=' + shlex.quote(err))
print('ADONE=' + ('1' if completed else ''))
# QUOTA is dsh-llm's code for an exhausted balance or quota (insufficient balance on DeepSeek):
# pay-as-you-go, so no reset time; the runner stops with the session kept.
print('AQUOTA=' + ('1' if code == 'QUOTA' else ''))
PY
)"
    [ -n "$ASESSION" ] && SESSION=$ASESSION
    if [ "$ARC" -eq 0 ] && [ -n "$ADONE" ] && [[ $ATEXT =~ [^[:space:]] ]]; then
      AKIND=ok
    elif [ -n "$AQUOTA" ]; then
      AKIND=quota; ATEXT=$AERR
    else
      AKIND=error; [ -n "$AERR" ] && ATEXT="${ATEXT:+$ATEXT
}$AERR"
      [ -z "$ATEXT" ] && ATEXT=$(tail -n 5 "$alog.err" 2>/dev/null)
      [ -n "$ATEXT" ] || ATEXT="dsh exited without response text"
    fi
  elif [ "$AGENT" = mcode ]; then
    # One shot in, ExecResult JSON out. The JSON is only printed at the end, so this agent's
    # stall detector is disabled above; the outer timeout and the runner deadline still apply.
    local args=(exec --cwd "$CWD" --permission full --output-format json
      --timeout "${cap}s" --max-steps 200 --prompt-mode coding --model "$CUR_MODEL")
    [ -z "$EFFORT" ] || args+=(--effort "$EFFORT")
    [ -n "$resumable" ] && args+=(--session "$SESSION")
    (umask 077; printf '%s' "$prompt" >"$alog.prompt")
    ( cd "$CWD" && printf '%s' "$prompt" | timeout -k 60 "$cap" mcode "${args[@]}" --input - ) \
      >"$alog.json" 2>"$alog.err" 6>&- 5>&- &
    CHILD=$!; flock -u 5; exec 5>&-; wait_attempt "$alog.json"
    ASESSION="" AKIND=error ATEXT="" AERR=""
    eval "$(python3 - "$alog.json" <<'PY'
import json, shlex, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {}
status = d.get('status') or ''
output = d.get('output') or ''
error = (d.get('error') or {}).get('message') or ''
session = d.get('sessionId') or ''
kind = 'ok' if status == 'succeeded' and output.strip() else 'error'
if error and ('429' in error or '用量上限' in error or 'rate_limit' in error.lower()):
    kind = 'quota'
print('AKIND=' + shlex.quote(kind))
print('ATEXT=' + shlex.quote(output or error))
print('AERR=' + shlex.quote(error))
print('ASESSION=' + shlex.quote(session))
PY
)"
    [ -n "$ASESSION" ] && SESSION=$ASESSION
    if [ "$ARC" -ne 0 ] && [ "$AKIND" = ok ]; then AKIND=error; fi
    if [ -z "$ATEXT" ]; then ATEXT=$(tail -n 5 "$alog.err" 2>/dev/null); fi
    [ -n "$ATEXT" ] || ATEXT="mcode exited without response text"
  else
    local sub=(exec) tail_args=()
    [ -n "$resumable" ] && sub=(exec resume) && tail_args=("$SESSION")
    rm -f "$DIR/last-message.md"   # never report a previous attempt's message as this one's
    # --json: session id and errors come from structured events (thread.started, error,
    # turn.failed) instead of grepping human-readable output; -o keeps the final message.
    ( cd "$CWD" && exec timeout -k 60 "$cap" codex "${sub[@]}" --json \
        -c "model=\"$CUR_MODEL\"" -c "model_reasoning_effort=\"$EFFORT\"" \
        --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check \
        -o "$DIR/last-message.md" "${tail_args[@]}" "$prompt" </dev/null ) >"$alog.jsonl" 2>"$alog.err" 6>&- 5>&- &
    CHILD=$!; flock -u 5; exec 5>&-; wait_attempt "$alog.jsonl"
    eval "$(python3 - "$alog.jsonl" <<'PY'
import json, re, shlex, sys
# Quota wording from the codex 0.154.0 binary: usage limit (with or without a reset time),
# workspace out of credits / credit limit, spend cap. Only top-level error events count, so
# tool output that merely mentions these words is never mistaken for a quota stop.
QUOTA = re.compile(r"hit your usage limit|reached your usage limit|usage limit reached|"
                   r"out of credits|credit limit|spend cap", re.I)
session, top_errors, turn_failures = '', [], []
for line in open(sys.argv[1], errors='replace'):
    line = line.strip()
    if not line.startswith('{'):
        continue
    try:
        e = json.loads(line)
    except ValueError:
        continue
    t = e.get('type')
    if t == 'thread.started' and not session:
        session = e.get('thread_id') or ''
    elif t == 'error':
        top_errors.append(e.get('message') or '')
    elif t == 'turn.failed':
        turn_failures.append((e.get('error') or {}).get('message') or '')
# The terminal error is the last turn.failed; a top-level error only stands in when the run
# ended without one (killed, timed out). Earlier non-fatal notices never decide the outcome.
final = turn_failures[-1] if turn_failures else (top_errors[-1] if top_errors else '')
print('ASESSION=' + shlex.quote(session))
print('AQUOTA=' + shlex.quote(final if QUOTA.search(final) else ''))
print('AERR=' + shlex.quote(final))
PY
)"
    [ -n "$ASESSION" ] && SESSION=$ASESSION
    ATEXT=$(cat "$DIR/last-message.md" 2>/dev/null)
    if [ "$ARC" -eq 0 ]; then
      AKIND=ok
    elif [ -n "$AQUOTA" ]; then
      AKIND=quota; ATEXT=$AQUOTA
    else
      AKIND=error; [ -z "$ATEXT" ] && ATEXT=${AERR:-$(tail -n 5 "$alog.err" 2>/dev/null)}
    fi
  fi
}

# ---- later: wait for an external result without holding the agent lock ----------------
# A DONE report may carry {"later": {"at": "...", "about": "...", "key": "..."}}: instead of
# ending, the task is woken at `at`, re-enters its agent queue and runs one attempt with the
# about text. The wait releases the agent lock (the session lock stays, so nothing else can
# resume this session) and keeps no run slot. `-now` appends wake it early; a cancel stops it.
# No systemd timer: the runner sleeps, and a runner killed during the sleep is the reaper's
# business. A task whose report never asked waits nowhere.
wait_later() {  # 0 scheduled and the loop must continue; 1 no later; 2 scheduled but re-lock failed
  [ "$LATER_USED" -lt "$LATER_MAX" ] || return 1
  session_exists || return 1
  printf '%s' "$ATEXT" >"$DIR/.later-receipt.txt"
  local out
  if ! out=$(timeout 10 python3 "$HELPER_DIR/receipt.py" later --dir "$DIR" --run "$RUN_NO" \
        --deadline "$DEADLINE_EPOCH" --min-run "$((MIN_RUN_SEC + KILL_MARGIN))" \
        --used "$LATER_USED" --maximum "$LATER_MAX" --text-file "$DIR/.later-receipt.txt" 2>>"$DIR/run.log"); then
    echo "---- $(ts) later: parser failed; ending normally"
    return 1
  fi
  eval "$(printf '%s\n' "$out" | grep -E '^LATER_(STATE|AT)=[A-Za-z0-9]+$')"
  [ "${LATER_STATE:-}" = wait ] || return 1
  echo "---- $(ts) later: waiting until $(date -d "@$LATER_AT" '+%F %T') without the $AGENT lock (session lock kept)"
  WAITING=later WAKE_AT=$LATER_AT
  write_result
  release_agent_lock
  echo "---- $(ts) later: released the $AGENT lock for the later wait (session lock kept)"
  local at=$LATER_AT woke=""
  while [ "$(now)" -lt "$at" ] && ! inbox_has_now && [ ! -e "$DIR/cancel-requested" ]; do
    apply_budget
    if [ "$(remaining)" -le $((MIN_RUN_SEC + KILL_MARGIN)) ]; then
      WAITING="" WAKE_AT=""
      mv -f "$DIR/later.json" "$DIR/later-$RUN_NO.json"
      rm -f "$DIR/later-prompt.txt"
      STATE=timeout STOP_REASON=deadline
      FINAL_TEXT="$ATEXT
later 等待期间截止时间已到；会话保留。"
      return 2
    fi
    sleep "$POLL_SEC" & CHILD=$!; wait "$CHILD"; CHILD=""
  done
  [ "$(now)" -ge "$at" ] && woke=1
  WAKE_AT=""
  [ ! -e "$DIR/later.json" ] || mv -f "$DIR/later.json" "$DIR/later-$RUN_NO.json"
  cancel_guard
  write_result
  if [ -n "$woke" ]; then
    LATER_USED=$((LATER_USED + 1))
    NEXT_KIND=later
    echo "---- $(ts) later: reached the time; re-queuing for the $AGENT lock, session $SESSION"
  else
    NEXT_KIND=append
    echo "---- $(ts) later: woken early by an appended instruction; delivering it now"
  fi
  write_result
  local lock_budget=$(( $(remaining) - MIN_RUN_SEC - KILL_MARGIN ))
  if ! take_lock "$(( lock_budget > 0 ? lock_budget : 0 ))"; then
    STATE=timeout STOP_REASON=lock_deadline
    FINAL_TEXT="$ATEXT
later 到点后重新排队等 $AGENT 锁，截止前没轮到；会话保留。"
    [ -n "$HINT_UNTIL" ] && STATE=quota STOP_REASON=reset_after_deadline
    return 2
  fi
  return 0
}

# ---- attempts ---------------------------------------------------------------------
# ATTEMPTS counts tries at the task (first run, retries after failures). Delivering an appended
# instruction continues the current attempt in the same session and does not use up a retry.
STATE=running
while [ "$ATTEMPTS" -lt "$MAX_ATTEMPTS" ] || [ "$NEXT_KIND" = append ] || [ "$NEXT_KIND" = later ]; do
  cancel_guard
  slot_budget=$(( $(remaining) - MIN_RUN_SEC - KILL_MARGIN ))
  if ! acquire_slot "$(( slot_budget > 0 ? slot_budget : 0 ))"; then
    if [ "$ATTEMPTS" -eq 0 ]; then STATE=blocked; else STATE=timeout; fi
    STOP_REASON=slot_deadline
    FINAL_TEXT="${FINAL_TEXT:-同时在跑的 $AGENT 委派任务已满 $AGENT_SLOTS 个，截止前没轮到。}"; break
  fi
  cap=$(( $(remaining) - KILL_MARGIN ))
  [ "$cap" -gt "$TIMEOUT" ] && cap=$TIMEOUT
  min_start=$MIN_RUN_SEC
  [ "$TIMEOUT" -lt "$min_start" ] && min_start=$TIMEOUT
  if [ "$cap" -lt "$min_start" ]; then
    release_slot
    STATE=timeout; STOP_REASON=deadline; FINAL_TEXT="${FINAL_TEXT:-截止前剩余时间不足，未再尝试。}"; break
  fi
  kind=$NEXT_KIND
  # A later turn is a real model call, but it has its own budget (LATER_MAX); it does not spend
  # a retry. A failure during/after it goes down the ordinary retry path and does.
  [ "$kind" = append ] || [ "$kind" = later ] || ATTEMPTS=$((ATTEMPTS + 1))
  apply_override
  # Recheck every attempt, including overrides/resumes: cached task metadata must
  # not resurrect a model the catalog has since removed or started charging for.
  if [ "$AGENT" = opencode ] && [ -n "${FREE_POOL_REPORT:-}" ]; then
    pool_csv=$(IFS=,; echo "${MODEL_POOL[*]}")
    gate=()
    [[ $NAME == patrol-* ]] && gate+=(--patrol)
    if ! allowed_pool=$(python3 "$HELPER_DIR/select-free-models.py" \
        "${gate[@]}" --report "$FREE_POOL_REPORT" --filter "$pool_csv"); then
      release_slot
      STATE=blocked FAILURE_REASON=free_pool_unavailable
      FINAL_TEXT="免费模型证据失效或没有可用免费候选；未调用推理，等待自动审计恢复。"
      break
    fi
    for ((pool_offset=0; pool_offset<${#MODEL_POOL[@]}; pool_offset++)); do
      candidate_idx=$(( (MODEL_IDX + pool_offset) % ${#MODEL_POOL[@]} ))
      candidate_model=${MODEL_POOL[$candidate_idx]}
      if [[ $NAME == patrol-* && $kind == continue ]] &&
         [[ ${TIMED_OUT_MODELS[$candidate_model]:-0} == 1 || ${LIMITED_MODELS[$candidate_model]:-0} == 1 ]]; then
        continue
      fi
      if grep -Fxq "${MODEL_POOL[$candidate_idx]}" <<<"$allowed_pool"; then
        MODEL_IDX=$candidate_idx CUR_MODEL=${MODEL_POOL[$candidate_idx]}
        break
      fi
    done
    if [ "$pool_offset" -eq "${#MODEL_POOL[@]}" ]; then
      release_slot
      ATTEMPTS=$((ATTEMPTS - 1))
      STATE=failed FAILURE_REASON=pool_exhausted STOP_REASON=attempt_budget
      break
    fi
  fi
  if [ "$AGENT" = agy ] && [ "$CUR_MODEL" != "${VALIDATED_AGY_MODEL:-}" ]; then
    if ! python3 "$HELPER_DIR/agy-stream.py" validate-model "$CUR_MODEL"; then
      release_slot
      STATE=blocked FAILURE_REASON=invalid_agy_model FINAL_TEXT="agy 需要可用的模型 ID（gemini-4 / orchestrator / claude-5.5）。"
      break
    fi
    VALIDATED_AGY_MODEL=$CUR_MODEL
  fi
  LAST_MODEL=$CUR_MODEL
  write_result
  echo "---- $(ts) attempt $ATTEMPTS/$MAX_ATTEMPTS ($kind) cap=${cap}s session=${SESSION:--} model=$CUR_MODEL${EFFORT:+/$EFFORT}"
  run_attempt "$cap"
  # A session ID or step_start alone is not progress. One model generating before
  # 429 earns one bounded same-session handoff; sustained generation (a second
  # generating model or any non-429 outcome) reopens the full price-checked pool.
  if [[ $SCAN == probe ]]; then
    if [[ $AKIND != rate_limited ]]; then
      SCAN=full
    elif [[ $GENERATED == 1 ]]; then
      if [[ $PROBE_EXTENDED == 0 ]]; then
        PROBE_EXTENDED=1
        PROBE_LIMIT=$((PROBE_LIMIT + 1))
      else
        SCAN=full
      fi
    fi
  fi
  if [ -n "$STALLED" ]; then run_record "$ARC" stalled; else run_record "$ARC" "$AKIND"; fi
  release_slot
  update_usage
  apply_budget   # a retry/resume budget changed during the attempt counts for the decision below
  if ! lock_session; then
    STATE=blocked; FAILURE_REASON=session_busy; STOP_REASON=session_busy; FINAL_TEXT="会话 $SESSION 已有别的派发任务在写，拒绝并发续跑。"; break
  fi
  # An attempt that got through proves the quota is back: drop a quota hint left by anyone.
  if [ "$AKIND" != quota ] && [ -e "$QUOTA_HINT" ]; then rm -f "${QUOTA_HINT:?}"; fi
  if [ -n "$STALLED" ]; then
    # A stall is a failed attempt: it uses the retry budget (MAX_ATTEMPTS), never QUOTA_RESUMES,
    # and goes down the ordinary error path - next pool model, same session when there is one.
    CONSECUTIVE_STALLS=$((CONSECUTIVE_STALLS + 1))
    [ "$AKIND" = ok ] && AKIND=error
    ATEXT="${ATEXT:+$ATEXT
}runner：$STALL_NOTE"
  else
    CONSECUTIVE_STALLS=0
  fi
  RC=$ARC; FINAL_TEXT=$ATEXT
  echo "---- $(ts) attempt $ATTEMPTS ($kind) rc=$ARC kind=$AKIND session=${SESSION:--}${INTERRUPTED:+ interrupted}${STALLED:+ stalled}"
  printf '%s\n' "$ATEXT" | tail -n 8 | redact | sed 's/^/     | /'

  if [ -n "$INTERRUPTED" ]; then
    # The resumed session carries on this same attempt with the appended text.
    CONSECUTIVE_STALLS=0
    NEXT_KIND=append INTERRUPT_NOTE=1; write_result; continue
  fi
  if [ -n "$STALLED" ] && [ "${#MODEL_POOL[@]}" -le 1 ] \
     && [ "$MAX_CONSECUTIVE_STALLS" -gt 0 ] \
     && [ "$CONSECUTIVE_STALLS" -ge "$MAX_CONSECUTIVE_STALLS" ]; then
    STATE=failed STOP_REASON=consecutive_stalls FAILURE_REASON=stalled
    FINAL_TEXT="${ATEXT:+$ATEXT
}runner：连续 ${CONSECUTIVE_STALLS} 次 attempt 因 stall 中止；已停止自动重试并释放 $AGENT 锁，保留会话供追加指令或排查。"
    echo "---- $(ts) consecutive_stalls: stopping after ${CONSECUTIVE_STALLS} consecutive stalled attempts (limit ${MAX_CONSECUTIVE_STALLS})"
    break
  fi
  if [ "$AKIND" = ok ]; then
    if ! inbox_close if-empty; then
      echo "---- $(ts) finished with appended instruction(s) waiting; delivering them"
      NEXT_KIND=append; continue
    fi
    wait_later; later_rc=$?
    [ "$later_rc" -eq 0 ] && continue
    [ "$later_rc" -eq 2 ] && break
    STATE=ok STOP_REASON=completed; break
  fi
  if [ "$NO_RESPONSE" = 1 ]; then COLD_MODELS["$CUR_MODEL"]=1; fi
  if [ "$AGENT" = opencode ]; then
    if [ "$ARC" -eq 124 ] || [ -n "$STALLED" ]; then TIMED_OUT_MODELS["$CUR_MODEL"]=1; fi
    if [ "$AKIND" = rate_limited ]; then LIMITED_MODELS["$CUR_MODEL"]=1; fi
    # Each attempt may be silent OR quota-refused; a mixed pool is unavailable too.
    if [ "$NO_RESPONSE" != 1 ] && [ "$AKIND" != rate_limited ]; then POOL_UNAVAILABLE=0; fi
  fi
  # A patrol whose every pool model was silent or refused by the free window has nothing to gain
  # from the second lap. v2 reports the refusal as an error event next to a step_start, so the
  # old "no non-error event" test no longer catches it; track the refusal explicitly.
  if [ "$AGENT" = opencode ] && [[ $NAME == patrol-* ]] \
     && [ "$POOL_UNAVAILABLE" = 1 ]; then
    pool_unavailable=1
    for pool_model in "${MODEL_POOL[@]}"; do
      # Price/membership exclusions are not unanswered inference attempts.
      if [ -n "${FREE_POOL_REPORT:-}" ] && ! grep -Fxq "$pool_model" <<<"$allowed_pool"; then continue; fi
      if [ "${COLD_MODELS[$pool_model]:-0}" = 1 ] || [ "${LIMITED_MODELS[$pool_model]:-0}" = 1 ]; then continue; fi
      pool_unavailable=0
    done
    if [[ $SCAN == probe && $ATTEMPTS -ge $PROBE_LIMIT ]]; then pool_unavailable=1; fi
    if [ "$pool_unavailable" = 1 ]; then
      FAILURE_REASON=pool_no_response STATE=failed
      [ -n "$FREE_RESET_AT" ] && POOL_RESET_AT=$FREE_RESET_AT
      FINAL_TEXT="No completed response from sampled patrol pool model (only errors, free-limit refusals or silence); deferring to supervisor cooldown. $ATEXT"
      echo "---- $(ts) $FAILURE_REASON: skipping the second pool lap${POOL_RESET_AT:+ (free window resets at $(date -d "@$POOL_RESET_AT" '+%F %T'))}"
      break
    fi
  fi
  [ "$ARC" -eq 124 ] && echo "---- attempt hit its timeout"
  NEXT_KIND=continue

  wake=""
  if [ "$AKIND" = quota ]; then
    if [ "$AGENT" = agy ] && [ -n "$AGY_RESET" ]; then
      wake=$((AGY_RESET + ${QUOTA_WAKE_PAD_SEC:-60})); echo "---- quota resets $(date -d "@$AGY_RESET" '+%F %T') (from agy usage)"
    elif [ "$AGENT" = codex ] && [ -n "$SESSION" ] && reset=$(codex_reset_epoch "$SESSION"); then
      wake=$((reset + ${QUOTA_WAKE_PAD_SEC:-60})); echo "---- quota resets $(date -d "@$reset" '+%F %T') (from rollout)"
    elif [ "$AGENT" = mcode ] && reset=$(mcode_reset_epoch); then
      wake=$((reset + ${QUOTA_WAKE_PAD_SEC:-60})); echo "---- quota resets $(date -d "@$reset" '+%F %T') (from MiniMax plan)"
    elif reset=$(next_reset_epoch "$ATEXT"); then
      # Minute precision: "12:54 AM" can mean 00:54:59.
      wake=$((reset + ${QUOTA_WAKE_PAD_SEC:-120})); echo "---- quota resets $(date -d "@$reset" '+%F %T') (from message)"
    fi
    if [ -z "$wake" ]; then STATE=quota; STOP_REASON=quota_reset_unknown; break; fi
  else
    wake=$(( $(now) + RETRY_WAIT ))
    if [ "${#MODEL_POOL[@]}" -gt 1 ]; then
      MODEL_IDX=$(( (MODEL_IDX + 1) % ${#MODEL_POOL[@]} ))
      CUR_MODEL=${MODEL_POOL[$MODEL_IDX]}
      echo "---- $(ts) switching to model $CUR_MODEL for the next attempt"
      # Another model is not rate-limited by this one: retry soon (at once after a rate limit,
      # which the next model's call answers within seconds either way); wait the full time only
      # after the whole pool has failed once in a row.
      if [ "$AGENT" = opencode ] && [[ $NAME == patrol-* ]] && { [ "$ARC" -eq 124 ] || [ -n "$STALLED" ] || [ "$AKIND" = rate_limited ]; }; then
        wake=$(now)
      elif [ "$MODEL_IDX" -ne 0 ]; then
        if [ "$AKIND" = rate_limited ]; then wake=$(now); else wake=$(( $(now) + FALLBACK_WAIT )); fi
      fi
    fi
  fi
  if [ "$ATTEMPTS" -ge "$MAX_ATTEMPTS" ] || [ -z "$SESSION" -a "$AKIND" = quota ] \
     || [ $(( DEADLINE_EPOCH - wake )) -lt $((MIN_RUN_SEC + KILL_MARGIN)) ]; then
    if [ "$ATTEMPTS" -ge "$MAX_ATTEMPTS" ]; then STOP_REASON=attempt_budget
    elif [ -z "$SESSION" ] && [ "$AKIND" = quota ]; then STOP_REASON=no_session
    elif [ "$AKIND" = quota ]; then STOP_REASON=reset_after_deadline
    else STOP_REASON=retry_after_deadline; fi
    if [ "$AKIND" = quota ]; then
      STATE=quota
    elif [ "$ARC" -eq 124 ] || [ "$(remaining)" -lt $((MIN_RUN_SEC + KILL_MARGIN)) ]; then
      STATE=timeout   # the attempt ran into the deadline, or no time is left for another one
    else
      STATE=failed
    fi
    break
  fi
  if [ "$AKIND" = quota ]; then
    if [ "$QUOTA_RESUMES_USED" -ge "$QUOTA_RESUMES" ]; then
      STATE=quota STOP_REASON=quota_resume_budget
      FINAL_TEXT="$ATEXT
已达自动额度续跑上限 $QUOTA_RESUMES；保留会话与产物。再次 resume 会重放历史上下文，需显式追加任务或带产物另开任务。"
      echo "---- quota resume budget exhausted ($QUOTA_RESUMES_USED/$QUOTA_RESUMES)"
      break
    fi
    QUOTA_RESUMES_USED=$((QUOTA_RESUMES_USED + 1))
  fi
  WAITING=$AKIND WAKE_AT=$wake
  case "$WAITING" in error|rate_limited) WAITING=retry ;; esac
  echo "---- $(ts) $AKIND; sleeping until $(date -d "@$wake" '+%F %T')"
  # Persist the learned session and the wait before sleeping: `status` otherwise showed a
  # stale result.env (no session, UPDATED at start) for the whole quota wait.
  write_result
  if [ "$AKIND" = quota ]; then
    # A silent quota wait looked like a hang and got review-merge-1514-1515 cancelled (2026-09-15).
    # 60s like the end-of-task notice. It used to be 30s, and `openclaw message send` takes
    # 13-25s just to start on this host (both legs at once), so Telegram missed three of these
    # notices on 2026-09-26/27, each exactly at the limit. Nothing else bounds this wait (the
    # cancel path's 30s is bounded by the stop budget; this is not that path); the agent lock
    # is released right after it.
    Q_RAW=$(quota_line)
    Q_SHORT=$(compact_quota "$Q_RAW")
    Q_RECOVER=$(quota_recovery_stamp "$Q_RAW")
    Q_NOTES="续跑会重放上下文"
    [ -n "$Q_SHORT" ] && Q_NOTES="${Q_SHORT} · $Q_NOTES"
    if [ -n "$Q_RECOVER" ]; then
      Q_RECOVER_LINE="额度预计 $Q_RECOVER 恢复。"
    elif [ -n "$Q_SHORT" ]; then
      Q_RECOVER_LINE="额度恢复时间见【备注】。"
    else
      Q_RECOVER_LINE=""
    fi
    Q_HEAD="将于 $(date -d "@$wake" '+%m-%d %H:%M') 自动续跑（第 $QUOTA_RESUMES_USED/$QUOTA_RESUMES 次），任务未卡住，不用取消。"
    [ -z "$Q_RECOVER_LINE" ] || Q_HEAD+=$'\n'"$Q_RECOVER_LINE"
    QUOTA_NOTICE="⏳ $NAME · 额度等待中（$AGENT）

【结论】
$Q_HEAD

【备注】
$Q_NOTES"
    notify "$QUOTA_NOTICE" "quota:$QUOTA_RESUMES_USED" normal
    wake_origin quota "$QUOTA_NOTICE"
    # The wait releases the agent lock (kcn 2026-09-26: a claude task asleep on its 5h reset held
    # claude.lock for 4 hours while three others queued). The session lock stays, so nothing else
    # can resume this session meanwhile. The hint tells the next task of this agent that the
    # account is out, so it waits too instead of spending an attempt to find out.
    printf 'UNTIL=%s\nBY=%s\n' "$wake" "$ID" >"$QUOTA_HINT.$ID" && mv -f "$QUOTA_HINT.$ID" "$QUOTA_HINT"
    release_agent_lock
    echo "---- $(ts) released the $AGENT lock for the quota wait (session lock kept)"
    sleep "$(( wake - $(now) ))" &
    CHILD=$!; wait "$CHILD"; CHILD=""
    WAKE_AT=""
    cancel_guard
    # Back in the queue with the original QUEUED_AT: by then it has usually waited long enough to
    # be protected, so it goes first among the tasks of its agent unless one was queued earlier.
    lock_budget=$(( $(remaining) - MIN_RUN_SEC - KILL_MARGIN ))
    if ! take_lock "$(( lock_budget > 0 ? lock_budget : 0 ))"; then
      STATE=timeout STOP_REASON=lock_deadline; FINAL_TEXT="$ATEXT
额度恢复后重新排队等 $AGENT 锁，截止前没轮到；会话保留。"; break
    fi
  else
    # A retry wait ends early when an instruction is appended with -now: there is no quota to wait for.
    while [ "$(now)" -lt "$wake" ] && ! inbox_has_now; do
      sleep "$POLL_SEC" & CHILD=$!; wait "$CHILD"; CHILD=""
    done
    WAKE_AT=""
    cancel_guard
  fi
done
cancel_guard
WAITING="" WAKE_AT=""
[ "$STATE" = running ] && STATE=failed

OUTCOME=$(printf '%s\n' "$FINAL_TEXT" | grep -oE 'STATUS:[[:space:]]*(DONE|PARTIAL|BLOCKED)' | tail -1 | awk '{print $NF}' | sed 's/STATUS://')
if [ "$STATE" = ok ] && [ -z "$OUTCOME" ]; then
  STATE=unverified   # process finished cleanly, but the agent never said whether the task is done
elif [ "$STATE" = ok ] && [ "$OUTCOME" != DONE ]; then
  STATE=partial   # process finished cleanly, but the agent says the task is not done
fi
finish
case "$STATE" in ok) exit 0 ;; partial|unverified) exit 3 ;; quota|blocked) exit 75 ;; *) exit 1 ;; esac
