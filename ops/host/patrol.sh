#!/usr/bin/env bash
# clawock-patrol: round-the-clock review of KCNyu/clawock by the free opencode model.
# Each round is an ordinary agent-dispatch opencode task (status/append/cancel all work on it);
# it reads the repo in a detached worktree and may only file issues through the gate
# (file_issue.sh). This supervisor picks the round's area, keeps the worktree and issue snapshot
# fresh, gives way to kcn's own dispatched tasks, and backs off while the free tier is down.
# Maintained here; installed at /root/tools/clawock-patrol/patrol.sh (see README.md).
#
#   patrol.sh start | stop | status       # systemd service clawock-patrol
#   patrol.sh steer [--now] < note.md     # standing instruction for every later round
#                                         # (--now: also append it to the round running now)
#   patrol.sh once                        # one round in the foreground (trial)
#   patrol.sh run                         # the loop (what the service runs)
#
# Lessons carried over from the 08-25..09-06 issue loops (shared memory: clawock-issue-loop-0905,
# lessons-llm-output-and-reviews): rules the model does not follow must be gates; assign the area
# instead of letting the model pick; fresh session per round; fast-forward to origin/master every
# round; a free tier that is out of quota looks dead, so wait with backoff and never exit.
set -uo pipefail
export TZ=Asia/Shanghai HOME=/root
# Keep a PATH the caller already set (the service unit and tests provide one) and append the
# host's tool directories, so a caller-provided stub still wins.
export PATH="${PATH:+$PATH:}/root/.local/bin:/root/.local/share/pnpm:/root/.nvm/versions/node/v24.22.2/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

TOOL=${PATROL_TOOL_DIR:-/root/tools/clawock-patrol}
STATE=${PATROL_STATE_DIR:-/root/logs/clawock-patrol}
WT=/root/wt-patrol
LIVE=/root/.openclaw/workspace
REPO=KCNyu/clawock
DISPATCH_DIR=${PATROL_DISPATCH_DIR:-/root/tools/agent-dispatch}
DISPATCH=$DISPATCH_DIR/dispatch.sh
TASKS=${PATROL_TASKS_DIR:-/root/logs/agent-dispatch}
UNIT=clawock-patrol
# Same file the runner reads, so "how many slots exist" cannot drift between them.
. "$DISPATCH_DIR/limits.env"
# Run slots are per agent (slot-<agent>-<n>.lock, kcn 2026-09-25): a round only ever holds an
# opencode slot, so claude/codex work never waits for one.
ROUND_AGENT=opencode
AGENT_SLOTS="${AGENT_DISPATCH_MAX_RUNNING_OPENCODE:-${MAX_RUNNING_OPENCODE:-1}}"
. "$DISPATCH_DIR/resource-pressure.sh"
# Area order: $TOOL/rotation (read every round, so edits apply without a restart).
ROUND_GAP="${PATROL_ROUND_GAP:-600}"        # pause after a finished round
ROUND_DEADLINE_H="${PATROL_ROUND_HOURS:-1}"  # whole round incl. retries
ATTEMPT_TIMEOUT="${PATROL_ATTEMPT_TIMEOUT:-1200}"
AXIS_RETRIES="${PATROL_AXIS_RETRIES:-2}"      # times an unfinished area is dispatched again before the rotation moves on
[[ $AXIS_RETRIES =~ ^[0-9]+$ ]] || AXIS_RETRIES=2
# A whole pool refusing says nothing about when it will answer again. retryAfterMs varies by model
# and has been wrong by more than half a day (11-10 20:49 succeeded while the reported reset was
# 11-11 08:47), so retry at a short fixed interval. A reset inside MAX is still honoured exactly.
POOL_COOLDOWN="${PATROL_POOL_COOLDOWN:-600}"       # resample interval after a whole-pool refusal
POOL_MAX_COOLDOWN="${PATROL_POOL_MAX_COOLDOWN:-900}"  # longest retryAfter we sleep for; longer resamples
[[ $POOL_COOLDOWN =~ ^[0-9]+$ ]] || POOL_COOLDOWN=600
[[ $POOL_MAX_COOLDOWN =~ ^[0-9]+$ ]] || POOL_MAX_COOLDOWN=900
[ "$POOL_MAX_COOLDOWN" -ge "$POOL_COOLDOWN" ] || POOL_MAX_COOLDOWN=$POOL_COOLDOWN
PREEMPT_GRACE="${PATROL_PREEMPT_GRACE:-300}"  # wrap-up time a preempted round gets; 0 = cancel at once
[[ $PREEMPT_GRACE =~ ^[0-9]+$ ]] || PREEMPT_GRACE=300
mkdir -p "$STATE/drafts" "$STATE/filed"

log() { echo "$(date '+%F %T') $*"; }
now() { date +%s; }
notify() {
  # Telegram only (kcn 2026-09-26). A supervisor alert is the one message class that must not
  # depend on a warm conversation: WeChat answers a cold-session send with `ret=-2 prepare
  # failed`, the round carries on, and the alert is silently lost. Dispatch tasks keep the dual
  # send (`weixin,telegram` in dispatch.sh) — this file and gate_issue.py moved to Telegram,
  # both reading the same notify.env. A missing TELEGRAM_TARGET fails in the log, never skips
  # quietly.
  # shellcheck disable=SC1091
  ( . /root/tools/agent-dispatch/notify.env
    timeout 60 openclaw message send --channel "${TELEGRAM_CHANNEL:-telegram}" \
      --target "$TELEGRAM_TARGET" -m "$1" >/dev/null 2>&1 ) \
    || log "notify failed"
}
current_round() { cat "$STATE/current-round" 2>/dev/null; }
round_active() { [ -n "${1:-}" ] && [ "$(systemctl is-active "agent-dispatch-$1.service" 2>/dev/null)" = active ]; }

# Demand preempts patrol; capacity only gates admission. Counting all locks during a round
# counts patrol itself and cancels useful work when nobody is waiting. Always probe actual
# locks: a SLOT report can be stale (a runner killed mid-attempt never clears it).
slots_held() {  # <lock name prefix> <count>: how many of those slot locks are held now
  local i held=0
  for i in $(seq "$2"); do
    exec 7>"$TASKS/$1$i.lock"
    flock -n 7 || held=$((held + 1))
    exec 7>&-
  done
  echo "$held"
}
own_slots_busy() { [ "$(slots_held "slot-$ROUND_AGENT-" "$AGENT_SLOTS")" -ge "$AGENT_SLOTS" ]; }

task_agent() { sed -n 's/^AGENT=//p' "$1/meta.env" 2>/dev/null | head -1; }

# Only work the round can stand in the way of is demand: an opencode task (in practice a manual
# one) queued for the opencode lock or slot. A claude/codex task queued for its own lock or slot
# waits for its own agent; giving way would not start it any sooner (kcn 2026-09-25).
others_need_slot() {
  local unit id d mode=${1:-admission} own units parked=" " agent
  # Skip only this supervisor's own round, named by the authoritative current-round
  # marker. Skipping every `patrol-*` id also hid manual tasks that happened to use
  # that name, so a round ran on while they queued (2026-09-23).
  own=$(current_round)
  units=$(systemctl list-units 'agent-dispatch-*' --state=active --no-legend --plain 2>/dev/null | awk '{print $1}')
  # An agent asleep on a quota reset holds its lock until that reset, so every task
  # queued behind it is parked with it: neither side can start for hours. Counting that
  # queue as demand left patrol idle beside two free run slots while kcn's own tasks
  # waited for the reset (2026-09-24). Only the queue's own agent counts.
  for unit in $units; do
    id=${unit#agent-dispatch-}; id=${id%.service}
    [ -n "$own" ] && [ "$id" = "$own" ] && continue
    d=$TASKS/$id
    grep -qs '^WAITING=quota' "$d/result.env" || continue
    agent=$(task_agent "$d")
    [ -n "$agent" ] && parked="$parked$agent "
  done
  for unit in $units; do
    id=${unit#agent-dispatch-}; id=${id%.service}
    [ -n "$own" ] && [ "$id" = "$own" ] && continue
    d=$TASKS/$id
    agent=$(task_agent "$d")
    if grep -qs '^WAITING=slot' "$d/result.env"; then
      if [ "$agent" = "$ROUND_AGENT" ]; then echo "$id is waiting for an $ROUND_AGENT run slot"; return; fi
      continue
    fi
    [ "$agent" = "$ROUND_AGENT" ] || continue
    # The runner asks for a slot only after it holds its agent lock, so a task queued
    # behind that lock never wrote WAITING=slot and patrol kept its round (2026-09-23).
    # WAITING=lock is that queue: manual work outranks patrol, so it counts as demand —
    # unless that agent is parked on quota above, because then giving way frees a slot
    # for a task that cannot start.
    if grep -qs '^WAITING=lock' "$d/result.env"; then
      case "$parked" in *" $agent "*) continue ;; esac
      echo "$id is waiting for its agent lock"; return
    fi
    # A runner writes STATE=queued before it registers and publishes WAITING=lock: the task is
    # already queued behind the lock for those few seconds.
    if grep -qs '^STATE=queued' "$d/result.env"; then
      echo "$id is waiting for the opencode lock"; return
    fi
  done
  if [ "$mode" = admission ]; then
    if own_slots_busy; then echo "the $ROUND_AGENT run slot is busy"; return; fi
    memory_pressure_reason
  fi
  return 0
}

# Demand the round itself stands in the way of, so a wrap-up grace would make it wait:
# an opencode task queued behind the lock or slot this round holds. Rechecked at every poll
# of the grace.
round_blocks_someone() {
  local unit id d own agent
  own=$(current_round)
  for unit in $(systemctl list-units 'agent-dispatch-*' --state=active --no-legend --plain 2>/dev/null | awk '{print $1}'); do
    id=${unit#agent-dispatch-}; id=${id%.service}
    [ -n "$own" ] && [ "$id" = "$own" ] && continue
    d=$TASKS/$id
    agent=$(task_agent "$d")
    if [ "$agent" = "$ROUND_AGENT" ] && grep -qs '^WAITING=slot' "$d/result.env" && own_slots_busy; then
      echo "$id is waiting for an $ROUND_AGENT run slot and all $AGENT_SLOTS are busy"; return
    fi
    if [ "$agent" = "$ROUND_AGENT" ] && grep -qsE '^(WAITING=lock|STATE=queued)' "$d/result.env"; then
      echo "$id is queued behind the round's opencode lock"; return
    fi
  done
}

round_session() { ( SESSION=""; . "$TASKS/$1/result.env" 2>/dev/null; printf '%s' "$SESSION" ); }

# Appended to a round that has to give way: land what it has before the hard cancel.
wrapup_note() {  # <round no>
  cat <<NOTE
【巡检让路】有人工任务在排队，本轮要提前收尾：${PREEMPT_GRACE}s 内没结束会被直接取消，取消后会话不可续，没落地的发现全部丢失。
现在停止新的调查，只做下面三件事：
1. 已经对照 closed-lessons 反证仍成立的候选：按 $TOOL/issue-format.md 写成 $STATE/drafts/R$1-<slug>.md，运行 $TOOL/file_issue.sh <草稿> 提报。闸的规则和每轮上限照旧，证据不够的不要提。
2. 按收尾要求重写 $STATE/ledger.md（整份不超过 60 行）：「已覆盖」只写实际查完的；没查完的线索和证据不够的放进「候选」，写清缺什么证据；recent 轮留出未检查的提交。
3. 用中文简短报告本轮结论，最后一行输出 \`STATUS: PARTIAL\`，然后结束。
NOTE
}

prepare_worktree() {
  if [ ! -d "$WT/.git" ] && [ ! -f "$WT/.git" ]; then
    git -C "$LIVE" worktree add --detach "$WT" origin/master >/dev/null 2>&1 || return 1
  fi
  git -C "$WT" fetch -q origin master || return 1
  local data_sha
  export P_DATA_PLANE
  if git -C "$WT" fetch -q origin +refs/heads/data-plane:refs/remotes/origin/data-plane 2>/dev/null \
     && data_sha=$(git -C "$WT" rev-parse --verify 'refs/remotes/origin/data-plane^{commit}'); then
    P_DATA_PLANE="本轮抓取的 data-plane SHA 为 $data_sha。"
  else
    P_DATA_PLANE="⚠️ data-plane 版本未确认。不得把旧引用当作最新发布，涉及发布现状的结论留待复核，并在回执注明版本未确认。"
    log "data-plane fetch failed: $P_DATA_PLANE"
  fi
  # The worktree is the supervisor's: a round that wrote a tracked file (R345 re-ran the quote
  # modules and rewrote portfolio.json) must not block every later refresh. A plain checkout
  # refused such a file and the loop failed silently for 5h (2026-09-29); -f discards it, logged.
  git -C "$WT" diff --quiet HEAD 2>/dev/null \
    || log "discarding a round's tracked changes: $(git -C "$WT" diff --name-only HEAD | xargs)"
  git -C "$WT" checkout -q -f --detach origin/master && git -C "$WT" reset -q --hard origin/master \
    && git -C "$WT" clean -fdq
}

snapshot_issues() {
  local tmp="$STATE/.issues.json"
  gh issue list -R "$REPO" --state all --limit 2000 \
    --json number,title,state,stateReason,createdAt,closedAt >"$tmp" 2>/dev/null || return 1
  python3 - "$tmp" "$STATE" <<'PY' || return 1
import datetime, json, sys
from pathlib import Path
issues = json.load(open(sys.argv[1]))
state = Path(sys.argv[2])
(state / "issue_snapshot.json").write_text(json.dumps({"all": issues}, ensure_ascii=False))
cut = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)).isoformat()
open_ = [i for i in issues if i["state"] == "OPEN"]
closed = [i for i in issues if i["state"] == "CLOSED" and (i.get("closedAt") or "") >= cut]
lines = [f"# clawock issues（快照 {datetime.datetime.now():%F %H:%M}）", "", f"## open（{len(open_)}）"]
lines += [f"- #{i['number']} {i['title']}" for i in open_] or ["- （无）"]
lines += ["", "## 最近 30 天关闭（原因：COMPLETED=修了，NOT_PLANNED=不做/不成立）"]
lines += [f"- #{i['number']} [{i.get('stateReason') or '-'}] {i['title']}" for i in closed[:120]] or ["- （无）"]
(state / "open-issues.md").write_text("\n".join(lines) + "\n")
PY
}

# The worktree's HEAD for the round prompt: hash and subject, cut by characters. `cut -c`
# cuts bytes: a Chinese subject split mid-character became invalid UTF-8, render() could
# not print it, and every dispatch failed until HEAD moved (2026-09-29, #2168's subject).
head_line() {  # <worktree>
  git -C "$1" log -1 --format='%h %<(72,trunc)%s' | sed 's/ *$//'
}

# Replace {{KEY}} placeholders; values come from the environment of this function's caller.
render() {
  python3 - "$TOOL/round-prompt.md" <<'PY'
import os, re, sys
text = open(sys.argv[1]).read()
print(re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: os.environ.get("P_" + m.group(1), m.group(0)), text), end="")
PY
}

# Issues whose title carries the prefix but whose body lacks the gate's marker went around it.
audit_ungated() {  # <epoch the round started>
  local since; since=$(date -u -d "@$1" +%FT%TZ)
  gh api --paginate --slurp "repos/$REPO/issues?state=all&since=$since&per_page=100" 2>/dev/null | python3 -c '
import json, sys
pages = json.load(sys.stdin)
rows = [i for page in pages for i in page] if pages and isinstance(pages[0], list) else pages
for i in rows:
    if (i.get("title", "").startswith("[patrol]") and "pull_request" not in i
            and i.get("created_at", sys.argv[1]) >= sys.argv[1]
            and "patrol-gate: passed" not in (i.get("body") or "")):
        print("#{} {}".format(i["number"], i["title"]))' "$since"
}

ROUND_ID=""
ROUND_YIELDED=0
# A round that did not finish (free tier out of quota, preempted) keeps its place in the rotation:
# the next round takes the same area again. The rotation is about one pass a day and the free
# tier's dead hours fall at the same time every night, so without this the same areas were lost
# every day (money on 10-07 twice and on 10-08). $STATE/rotation-hold is "<slots held back so
# far> <area being retried> <times retried>"; round numbers stay unique. After AXIS_RETRIES
# retries the area gives up its slot, so one area that cannot finish does not stop the rest.
rotation_hold() {  # prints "<skew> <axis> <tries>", zeros when the file is missing or damaged
  local skew="" held="" tries=""
  read -r skew held tries <"$STATE/rotation-hold" 2>/dev/null || true
  [[ $skew =~ ^[0-9]+$ ]] || skew=0
  [[ $tries =~ ^[0-9]+$ ]] || tries=0
  echo "$skew ${held:--} $tries"
}

rotation_axis() {  # <round number>
  local axes skew held index _
  read -r -a axes <<<"${PATROL_ROTATION:-$(sed 's/#.*//' "$TOOL/rotation" | xargs)}"
  read -r skew held _ < <(rotation_hold)
  index=$(( ((($1 - 1 - skew) % ${#axes[@]}) + ${#axes[@]}) % ${#axes[@]} ))
  # Borrow one repeat each, keeping the same period and every lens.
  if [ -z "${PATROL_ROTATION:-}" ] && [ "${#axes[@]}" = 44 ]; then
    case "$index:${axes[index]}" in
      6:logic|10:dsh|29:render)
        if [ "$held" = recent ] || { [ "$held" = - ] && [ -s "$STATE/recent-backlog.tsv" ]; }; then
          echo recent
          return
        fi ;;
    esac
  fi
  echo "${axes[index]}"
}

settle_slot() {  # <axis> finished|unfinished|unavailable
  local skew held tries next
  read -r skew held tries < <(rotation_hold)
  [ "$held" = "$1" ] || tries=0
  if [ "$2" = unavailable ]; then
    next="$((skew + 1)) $1 $tries"
    log "$1 unavailable; preserving its rotation slot without spending an area retry"
  elif [ "$2" = unfinished ] && [ "$tries" -lt "$AXIS_RETRIES" ]; then
    next="$((skew + 1)) $1 $((tries + 1))"
    log "$1 did not finish; it keeps its rotation slot (retry $((tries + 1))/$AXIS_RETRIES)"
  else
    [ "$2" = finished ] || log "$1 did not finish $((tries + 1)) times in a row; the rotation moves on"
    next="$skew - 0"
  fi
  # Keep line one readable by older supervisors. Commit the task key and
  # rotation together before releasing the adoption marker.
  printf '%s\n%s\n' "$next" "$ROUND_ID" >"$STATE/rotation-hold.tmp" &&
    mv "$STATE/rotation-hold.tmp" "$STATE/rotation-hold" || return 1
  ROUND_ID=""; rm -f "$STATE/current-round" "$STATE/yielding"
}

# Persist the circuit across supervisor restarts. An adopted round always runs to
# settlement first. Expiry admits a real round, so recovery needs no probe session.
pool_cooldown_remaining() {
  local until left
  until=$(cat "$STATE/pool-cooldown-until" 2>/dev/null) || until=0
  [[ $until =~ ^[0-9]{1,12}$ ]] || until=0
  left=$((until - $(now)))
  [ "$left" -gt 0 ] || left=0
  echo "$left"
}

record_plan_failure() {
  local failures=0
  if [ -r "$STATE/recent-plan-failures" ]; then read -r failures <"$STATE/recent-plan-failures"; fi
  [[ $failures =~ ^[0-9]+$ ]] || failures=0
  failures=$((failures + 1))
  echo "$failures" >"$STATE/recent-plan-failures"
  log "recent-backlog plan failed; preserving slot R$1 (failures=$failures)"
  if [ "$failures" = 2 ]; then notify "巡检 R$1 历史待核计划连续两次生成失败，已保留槽位"; fi
}

run_round() {  # returns 0 when the round finished (whatever it found), 1 when it failed/was preempted
  local n axis title body since start rid state reason
  ROUND_YIELDED=0 EVENT=other EVENT_KEY=""
  rid=$(current_round)
  # Adopt the existing independent unit after a supervisor-only upgrade/crash.
  # Never refresh/reset its worktree while that worker may still be reading it.
  if [ -n "$rid" ] && [ -r "$TASKS/$rid/meta.env" ]; then
    n=$(cat "$STATE/round-no")
    axis=${rid#patrol-}; axis=${axis%-????????-??????}
    start=$( . "$TASKS/$rid/meta.env"; date -d "$CREATED" +%s )
    ROUND_ID=$rid
    if [ "$(sed -n '2p' "$STATE/rotation-hold" 2>/dev/null)" = "$rid" ]; then
      log "already settled $rid"
      ROUND_ID=""; rm -f "$STATE/current-round" "$STATE/yielding"
      return 0
    fi
    log "adopting round R$n ($axis): $rid"
  else
    n=$(( $(cat "$STATE/round-no" 2>/dev/null || echo 0) + 1 ))
    axis=$(rotation_axis "$n")
    IFS=$'\t' read -r _ title body < <(grep -P "^$axis\t" "$TOOL/axes.tsv")
    [ -n "${title:-}" ] || { log "unknown axis $axis"; return 1; }
  
    local snapshot batch
    snapshot=$(date +%s)
    prepare_worktree || { log "worktree refresh failed"; return 1; }
    snapshot_issues || { log "issue snapshot failed"; return 1; }
    [ -f "$STATE/ledger.md" ] || printf '# clawock-patrol ledger\n\n（还没有轮次记录）\n' >"$STATE/ledger.md"
    since=$(cat "$STATE/recent-since" 2>/dev/null || date -d '-3 days' '+%F %T')
  
    export P_ROUND=$n P_AXIS_TITLE=$title P_HEAD="$(head_line "$WT")"
    export P_AXIS_BODY=${body//'{{RECENT_SINCE}}'/$since}
    if [ -s "$STATE/steer.md" ]; then export P_STEER; P_STEER=$(cat "$STATE/steer.md"); else export P_STEER="（暂无）"; fi
    # What patrol learned from its own issues (precision per lens, noise closures, recent filings,
    # the regression watch for recent rounds). A failure costs the round its history, not its run.
    export P_FEEDBACK
    P_FEEDBACK=$(PATROL_STATE="$STATE" PATROL_WORKTREE="$WT" timeout 150 python3 "$TOOL/patrol_intel.py" brief \
                   --axis "$axis" --since "$since" 2>/dev/null) || P_FEEDBACK=""
    [ -n "$P_FEEDBACK" ] || P_FEEDBACK="（反馈读取失败，本轮没有历史数据；证据与分级规则照旧，提报数量不限，见 issue-format.md）"
    if [ "$axis" = recent ]; then
      if ! batch=$(PATROL_STATE="$STATE" PATROL_WORKTREE="$WT" timeout 40 python3 "$TOOL/patrol_intel.py" recent-backlog plan "$n" "$since"); then
        EVENT=plan
        record_plan_failure "$n"
        return 1
      fi
      rm -f "$STATE/recent-plan-failures"
      P_AXIS_BODY="$batch"$'\n'"$P_AXIS_BODY"
      printf '%s\n%s\n' "$since" "$snapshot" >"$STATE/recent-window" || return 1
    fi
    render >"$STATE/round-prompt.md" || return 1
  
    start=$(date +%s)
    # dispatch.sh reserves the patrol- name prefix for this supervisor.
    local output rc=0
    output=$(AGENT_DISPATCH_PATROL=1 "$DISPATCH" opencode --name "patrol-$axis" --notify none --timeout "$ATTEMPT_TIMEOUT" \
            --deadline "$(date -d "+$ROUND_DEADLINE_H hours" '+%F %H:%M')" \
            --prompt-file "$STATE/round-prompt.md" 2>&1) || rc=$?
    rid=$(awk '/^dispatched /{print $2; exit}' <<<"$output")
    if [ "$rc" != 0 ] || [ -z "$rid" ]; then
      if [[ $output == *"FREE MODEL SELECTION REFUSED"* || $output == *"admission_unavailable"* ]]; then
        EVENT=admission ADMISSION_FAILED=1
        log "admission_unavailable reason=$(dispatch_reason "$output")"
        return 1
      fi
      log "dispatch failed rc=$rc reason=$(dispatch_reason "$output")"
      return 1
    fi
    echo "$n" >"$STATE/round-no"; echo "$rid" >"$STATE/current-round"; ROUND_ID=$rid
    log "round R$n ($axis) dispatched as $rid"
  fi

  # Give way gracefully when that costs nobody: tell the round to file what it has confirmed
  # and rewrite the ledger, and cancel it only if it is still running PREEMPT_GRACE seconds
  # later (a hard cancel kept nothing but already-filed issues). Cancel at once when the
  # round blocks someone, or has no session: then no step has run, there is nothing to
  # land, and an append could not reach the attempt anyway. The marker survives a
  # supervisor restart, so an adopted round is not told twice.
  local demand blocker yield_at=""
  reason=""
  [ "$(cut -d' ' -f1 "$STATE/yielding" 2>/dev/null)" = "$rid" ] && yield_at=$(cut -d' ' -f2 "$STATE/yielding")
  [[ $yield_at =~ ^-?[0-9]+$ ]] || yield_at=""
  while round_active "$rid" || [ ! -r "$TASKS/$rid/result.env" ]; do
    # Poll only the local terminal marker. The unit must still exit before settlement.
    local tick
    for tick in {1..6}; do
      sleep 5
      if grep -q '^FINISHED_EPOCH=[0-9]' "$TASKS/$rid/result.env" 2>/dev/null; then break; fi
    done
    if ! round_active "$rid" && [ -r "$TASKS/$rid/result.env" ]; then break; fi
    demand=$(others_need_slot monitor)
    [ -n "$demand" ] || continue
    blocker=$(round_blocks_someone)
    if [ -z "$yield_at" ] && [ -z "$blocker" ] && [ "$PREEMPT_GRACE" -gt 0 ] && [ -n "$(round_session "$rid")" ] \
       && wrapup_note "$n" | "$DISPATCH" append "$rid" >/dev/null 2>&1; then
      yield_at=$(now); echo "$rid $yield_at" >"$STATE/yielding"
      log "asking $rid to wrap up within ${PREEMPT_GRACE}s: $demand"
      continue
    fi
    if [ -n "$yield_at" ] && [ -z "$blocker" ] && [ $(( $(now) - yield_at )) -lt "$PREEMPT_GRACE" ]; then continue; fi
    reason=${blocker:-$demand}
    log "preempting $rid${yield_at:+ after a $(( $(now) - yield_at ))s wrap-up grace}: $reason"
    "$DISPATCH" cancel "$rid" >/dev/null 2>&1
    break
  done
  # Keep the completed round available for adoption if the GitHub audit fails.
  # Retrying must neither reset the worktree nor dispatch another worker.
  local bad
  if ! bad=$(audit_ungated "$start"); then
    log "issue audit failed for $rid; bypass status unknown; will retry"
    return 1
  fi
  # (subshell: result.env's STATE must not clobber this script's STATE directory)
  state=$( STATE="" OUTCOME=""; . "$TASKS/$rid/result.env" 2>/dev/null; printf '%s' "${STATE:-unknown}${OUTCOME:+/$OUTCOME}" )
  local how="" filed="" result
  if [ -n "$reason" ]; then how=preempted; elif [ -n "$yield_at" ]; then how=yielded; ROUND_YIELDED=1; fi
  EVENT_KEY=$rid
  local cursor=$start
  since=$(date -d "@$(( start - 3 * 86400 ))" '+%F %T')
  if [ "$axis" = recent ] && [ -f "$STATE/recent-window" ]; then
    # Reuse the planned boundary on adoption. Merges during fetch/dispatch
    # may be reviewed twice but cannot fall between two windows.
    since=$(head -1 "$STATE/recent-window")
    cursor=$(sed -n '2p' "$STATE/recent-window")
    [[ $cursor =~ ^[0-9]+$ ]] || return 1
  fi
  # Keep the previous DONE row visible to gap detection until capture succeeds.
  # As with the audit above, retry settlement by adopting this same round.
  if [ "$axis" = recent ] && [ "$state" = ok/DONE ] && [ -z "$how" ] && [ ! -f "$STATE/recent-since" ]; then
    if ! PATROL_STATE="$STATE" timeout 30 python3 "$TOOL/patrol_intel.py" recent-backlog capture \
        --since "$since" --exclude-task "$rid" >/dev/null; then
      log "WARNING: recent-backlog capture failed for $rid; keeping recent-since unchanged; will retry"
      return 1
    fi
  fi
  if [ "$axis" = recent ] && [ -f "$STATE/recent-plan-$n.json" ]; then
    local progress code=0
    progress=$(PATROL_STATE="$STATE" PATROL_WORKTREE="$WT" timeout 40 python3 "$TOOL/patrol_intel.py" \
      recent-backlog settle "$n" "$TASKS/$rid" "${how:+$how:}$state") || code=$?
    if [ "$code" != 0 ] && [ "$code" != 3 ]; then
      log "recent-backlog settlement failed for $rid; will retry"
      return 1
    fi
    log "recent-backlog $progress"
    if [ "$code" = 3 ] && [ "$state" = ok/DONE ] && [ -z "$how" ]; then
      EVENT=receipt state=partial/PARTIAL
    elif [ "$code" = 0 ] && [ "$state" = ok/DONE ] && [ -z "$how" ]; then
      rm -f "$STATE/health-receipt"
    fi
  fi
  # What the round routed through the gate, as a third `/` field of the result
  # (`ok/DONE/P1#2240 +2 digest`): readers that split STATE/OUTCOME ignore it (the dsh panel shows it).
  filed=$(PATROL_STATE="$STATE" timeout 30 python3 "$TOOL/patrol_intel.py" round-yield --task "$rid" 2>/dev/null | tr -d '\t/\n')
  result=$state
  [ -z "$filed" ] || { [[ $result == */* ]] || result="$result/"; result="$result/$filed"; }
  # One row per round. A second writer finishing the same round (an adopted
  # round audited twice) used to append it again, and the panel listed one
  # round as both "just ended" and "earlier" (#2305). The first row is the one
  # stamped when the round really ended, so it is the one kept.
  grep -q $'\t'"$rid"$'\t' "$STATE/rounds.tsv" 2>/dev/null \
    || printf '%s\tR%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$n" "$axis" "$rid" "${how:+$how:}$result" "$(( $(date +%s) - start ))" >>"$STATE/rounds.tsv" || return 1
  log "round R$n ($axis) ended: ${how:+$how, }$result"
  # A digest that is due is filed even on a day no new P3 arrives to trigger it from the gate.
  PATROL_STATE="$STATE" PATROL_WORKTREE="$WT" timeout 180 python3 "$TOOL/filing.py" flush-digest >/dev/null 2>&1 || true

  if [ -n "$bad" ]; then
    log "UNGATED issues: $bad"
    printf '%s R%s %s\n' "$(date '+%F %T')" "$n" "$bad" >>"$STATE/ungated.log"
    notify "⚠️ clawock 巡检 R$n 绕过闸直接开了 issue：$bad"
  fi
  [ -z "$reason" ] || { settle_slot "$axis" unfinished; return 1; }
  local failure
  failure=$( FAILURE_REASON=""; . "$TASKS/$rid/result.env" 2>/dev/null; printf '%s' "$FAILURE_REASON" )
  if [ "$failure" = free_pool_unavailable ]; then
    EVENT=admission ADMISSION_FAILED=1
    log "admission_unavailable during $rid"
    settle_slot "$axis" unavailable
    return 1
  fi
  local scheduled=""
  if [ -r "$TASKS/$rid/free-pool-selection.json" ]; then
    scheduled=$(python3 "$DISPATCH_DIR/select-free-models.py" --report "$STATE/free-pool-audit.json" \
      --settle "$TASKS/$rid" --delay "$POOL_COOLDOWN" --cap "$POOL_MAX_COOLDOWN") ||
      log "capacity update failed; falling back to bounded cooldown"
  fi
  if [ "$state" = failed ] && [ "$failure" = pool_no_response ]; then
    EVENT=capacity
    local reset_at until now_epoch
    now_epoch=$(now)
    reset_at=$( POOL_RESET_AT=""; . "$TASKS/$rid/result.env" 2>/dev/null; printf '%s' "${POOL_RESET_AT:-}" )
    until=$(( now_epoch + POOL_COOLDOWN ))
    # Honour a reset the runner actually saw, but only while it is inside the short cap. A
    # longer or missing claim is not a reason to stop sampling: it may be stale or per-model.
    if [[ $reset_at =~ ^[0-9]{1,12}$ ]] && [ "$reset_at" -gt "$now_epoch" ] \
       && [ "$reset_at" -le "$(( now_epoch + POOL_MAX_COOLDOWN ))" ]; then
      until=$reset_at
    fi
    if [[ $scheduled =~ ^[0-9]+$ ]]; then until=$scheduled; fi
    echo "$until" >"$STATE/pool-cooldown-until"
    log "pool_no_response: resampling $axis at $(date -d "@$until" '+%F %T')"
    settle_slot "$axis" unavailable
    return 1
  fi
  rm -f "$STATE/pool-cooldown-until"
  case "$state" in
    ok*|partial*|unverified*)
      # A round cut short never finished its review, whatever its last line claims.
      if [ "$axis" = recent ] && [ "$state" = ok/DONE ] && [ -z "$yield_at" ]; then
        date -d "@$cursor" '+%F %T' >"$STATE/recent-since.tmp" &&
          mv "$STATE/recent-since.tmp" "$STATE/recent-since" || return 1
      fi
      settle_slot "$axis" finished || return 1
      return 0 ;;
  esac
  settle_slot "$axis" unfinished
  return 1
}

prune() {  # patrol rounds are ours: keep a week of them
  find "$TASKS" -maxdepth 1 -type d -name 'patrol-*' -mtime +7 -exec rm -rf {} + 2>/dev/null
  find "$STATE/drafts" -type f -mtime +14 -delete 2>/dev/null
}

on_stop() {
  # The worker is an independent unit. Keep its marker/worktree for adoption after
  # restart; stopping supervision is not authorization to cancel dispatched work.
  log "supervisor stopping; preserving round ${ROUND_ID:-$(current_round)} for adoption"
  exit 0
}

dispatch_reason() {
  # Only emit fixed categories. Diagnostics may contain private paths or tokens.
  case "$1" in
    *"catalog/price sources"*) echo catalog_or_price_unavailable ;;
    *"free-price evidence"*) echo stale_or_missing_prices ;;
    *"seed changed"*) echo seed_drift ;;
    *"selection paused"*) echo selection_paused ;;
    *"admission_unavailable"*) echo admission_unavailable ;;
    *"FREE MODEL SELECTION REFUSED"*) echo free_selection_refused ;;
    *"Permission denied"*) echo permission_denied ;;
    *"No such file"*) echo missing_file ;;
    *"Traceback"*) echo python_error ;;
    *) echo unknown ;;
  esac
}

last_success() {
  awk -F '\t' '$5 ~ /^ok\/DONE(\/|$)/ {last=$1 " " $2} END {print last ? last : "none"}' "$STATE/rounds.tsv" 2>/dev/null || echo none
}

record_health() {
  local kind=$1 key=$2 old="" count=0 since=0 bucket=-1 last="" stamp hours
  stamp=$(now)
  read -r old count since bucket last 2>/dev/null < "$STATE/health-event" || :
  if [[ $kind != "$old" || ! $count =~ ^[0-9]+$ || ! $since =~ ^[0-9]+$ || ! $bucket =~ ^-?[0-9]+$ ]]; then
    count=0 since=$stamp bucket=-1
  fi
  if [[ -z $key || $key != "$last" ]]; then count=$((count + 1)); fi
  hours=$(( (stamp - since) / 3600 ))
  if [[ $kind == capacity && $count -ge 2 && $hours -gt $bucket ]]; then
    notify "巡检免费池不可用，连续 $count 次，持续 $(( (stamp - since) / 60 )) 分钟"
    bucket=$hours
  elif [[ $kind == admission && $count -ge 2 && $hours -gt $bucket ]]; then
    notify "巡检免费准入异常，连续 $count 次，持续 $(( (stamp - since) / 60 )) 分钟"
    bucket=$hours
  elif [[ $kind == receipt ]]; then
    # Receipt failures happen only on non-adjacent recent slots, so keep their
    # streak independent of intervening areas until a recent batch succeeds.
    local rcount=0 rbucket=-1 rlast=""
    read -r rcount rbucket rlast 2>/dev/null < "$STATE/health-receipt" || :
    [[ $rcount =~ ^[0-9]+$ ]] || rcount=0
    [[ $rbucket =~ ^-?[0-9]+$ ]] || rbucket=-1
    if [[ -z $key || $key != "$rlast" ]]; then rcount=$((rcount + 1)); fi
    if [[ $rcount == 2 && $rbucket == -1 ]]; then
      notify "巡检历史待核连续两次执行后回执缺失或不合法，保留当前批次"
      rbucket=0
    fi
    echo "$rcount $rbucket $key" >"$STATE/health-receipt.tmp" &&
      mv "$STATE/health-receipt.tmp" "$STATE/health-receipt"
    count=$rcount bucket=$rbucket
  fi
  echo "$kind $count $since $bucket $key" >"$STATE/health-event.tmp" &&
    mv "$STATE/health-event.tmp" "$STATE/health-event"
}

patrol_health() {
  local kind=none count=0 since=0 rest
  read -r kind count since rest 2>/dev/null < "$STATE/health-event" || :
  local rcount=0 rrest=""
  read -r rcount rrest 2>/dev/null < "$STATE/health-receipt" || :
  [[ $rcount =~ ^[0-9]+$ ]] || rcount=0
  local last stamp failures=0 health=ok
  last=$(last_success)
  stamp=$(date -d "${last% *}" +%s 2>/dev/null) || stamp=0
  if [ -r "$STATE/consecutive-failures" ]; then read -r failures < "$STATE/consecutive-failures"; fi
  [[ $failures =~ ^[0-9]+$ ]] || failures=0
  if (( $(now) - stamp >= 86400 )); then health=degraded
  elif [[ $kind == other && $count -ge 6 ]]; then health=degraded
  elif [[ $kind =~ ^(capacity|admission|receipt|plan)$ && $count -ge 2 ]] || (( rcount >= 2 )); then health=warning; fi
  echo "health=$health last_success=$last consecutive_failures=$failures category=$kind streak=$count since=$since"
}

audit_free_pool() {
  # Deterministic discovery, independent of whether any model answers. The helper's
  # cache bounds network work to once per hour (15 minutes after a source error).
  # Source failures stop new inference; a changed free set automatically changes selection.
  local rc=0
  timeout 50 python3 "$DISPATCH_DIR/audit-free-pool.py" --due \
    --repo-pool "$LIVE/ops/host/agent-dispatch/opencode-fallback-models" \
    --report "$STATE/free-pool-audit.json" || rc=$?
  # Attention can describe discoveries. Cached failures and lock contention can exit 0.
  [[ $rc == 0 || $rc == 2 ]] || return 1
  ADMISSION_RETRY=$(python3 "$DISPATCH_DIR/select-free-models.py" \
    --patrol --check-admission --report "$STATE/free-pool-audit.json")
}

loop() {
  trap on_stop TERM INT
  local fails=0 wait reason alerted=0 health previous
  if [ -r "$STATE/consecutive-failures" ]; then read -r fails < "$STATE/consecutive-failures"; fi
  [[ $fails =~ ^[0-9]+$ ]] || fails=0
  log "patrol loop started ($ROUND_AGENT slots: $AGENT_SLOTS; rotation: $(sed 's/#.*//' "$TOOL/rotation" | xargs))"
  while :; do
    ROUND_YIELDED=0 EVENT=other EVENT_KEY="" ADMISSION_FAILED=0 ADMISSION_RETRY=""
    if [ -z "$(current_round)" ]; then
      if ! audit_free_pool; then
        EVENT=admission ADMISSION_FAILED=1
        log "admission_unavailable: skipping probes and dispatch"
      fi
      wait=$(pool_cooldown_remaining)
      if [ "$wait" -gt 0 ]; then
        if [ "$wait" -gt "$POOL_MAX_COOLDOWN" ]; then
          # A file written by an older supervisor could still say 12h. Sleep the cap once,
          # then drop it and sample; otherwise an upgrade would inherit the old lock.
          log "pool_no_response: cooldown has ${wait}s left; resampling after the ${POOL_MAX_COOLDOWN}s cap"
          sleep "$POOL_MAX_COOLDOWN" & wait $!
          rm -f "$STATE/pool-cooldown-until"
        else
          log "pool_no_response: cooldown has ${wait}s left"
          sleep "$wait" & wait $!
        fi
        continue
      fi
    fi
    if [ "$ADMISSION_FAILED" = 0 ] && [ -z "$(current_round)" ]; then
      reason=$(others_need_slot)
      if [ -n "$reason" ]; then
        log "waiting: $reason"
        sleep 60 & wait $!
        continue
      fi
      timeout 70 python3 "$DISPATCH_DIR/probe-free-candidates.py" \
        --report "$STATE/free-pool-audit.json" --locks "$TASKS" || log "free candidate probe needs attention"
    fi
    previous=$(last_success)
    if [ "$ADMISSION_FAILED" = 0 ] && run_round; then
      wait=$ROUND_GAP
      if [ "$(last_success)" != "$previous" ]; then
        fails=0 alerted=0 EVENT=success
        rm -f "$STATE/degraded-alerted"
      elif [ "${ROUND_YIELDED:-0}" != 1 ]; then
        fails=$((fails + 1))
      fi
    else
      fails=$((fails + 1))
      wait=$(( 300 * (1 << (fails > 4 ? 4 : fails - 1)) )); [ "$wait" -gt 3600 ] && wait=3600
      if [ "$ADMISSION_FAILED" = 1 ]; then
        wait=${ADMISSION_RETRY:-900}
      elif [ "$EVENT" = capacity ]; then
        wait=$(pool_cooldown_remaining)
      fi
    fi
    if [ "${ROUND_YIELDED:-0}" != 1 ]; then record_health "$EVENT" "$EVENT_KEY"; fi
    echo "$fails" > "$STATE/consecutive-failures"
    health=$(patrol_health)
    log "$health"
    if [[ $health == health=degraded* && $alerted == 0 && ! -e "$STATE/degraded-alerted" ]]; then
      notify "⏸️ clawock 巡检未完成：$health，${wait}s 后重试"
      alerted=1
      touch "$STATE/degraded-alerted"
    fi
    prune
    if [[ $EVENT == capacity && $ADMISSION_FAILED == 0 ]]; then wait=$(pool_cooldown_remaining); fi
    log "next round in ${wait}s"
    sleep "$wait" & wait $!
  done
}

if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then return 0; fi

case "${1:-}" in
  run) loop ;;
  once) trap on_stop TERM INT; run_round ;;
  start)
    install -m 0644 "$TOOL/clawock-patrol.service" /etc/systemd/system/clawock-patrol.service
    systemctl daemon-reload && systemctl enable --now "$UNIT" && systemctl --no-pager status "$UNIT" | head -5 ;;
  stop) systemctl disable --now "$UNIT"; echo "stopped (issues filed so far: $STATE/filed/created.tsv)" ;;
  steer)
    now=""; [ "${2:-}" = --now ] && now=1
    note=$(cat); [ -n "$note" ] || { echo "empty note" >&2; exit 2; }
    printf -- '- （%s）%s\n' "$(date '+%m-%d %H:%M')" "$note" >>"$STATE/steer.md"
    echo "saved to $STATE/steer.md; every later round reads it"
    rid=$(current_round)
    if [ -n "$now" ] && round_active "$rid"; then
      printf '%s\n' "$note" | "$DISPATCH" append "$rid"
    fi ;;
  status)
    patrol_health
    if [ -r "$STATE/recent-plan-failures" ]; then echo "recent plan failures: $(cat "$STATE/recent-plan-failures")"; fi
    PATROL_STATE="$STATE" python3 "$TOOL/patrol_intel.py" recent-backlog status
    echo "service: $(systemctl is-active "$UNIT" 2>/dev/null) / $(systemctl is-enabled "$UNIT" 2>/dev/null)"
    rid=$(current_round); echo "current round: ${rid:-none}"
    echo "pool cooldown remaining: $(pool_cooldown_remaining)s"
    python3 "$DISPATCH_DIR/audit-free-pool.py" --status --report "$STATE/free-pool-audit.json" || true
    [ -s "$STATE/yielding" ] && echo "wrapping up since $(date -d "@$(cut -d' ' -f2 "$STATE/yielding")" '+%F %T') to give way"
    [ -n "$rid" ] && "$DISPATCH" status "$rid" | grep -E '^(STATE|ATTEMPTS|SESSION|WAITING)=|^unit:'
    echo "--- last rounds"; tail -n 8 "$STATE/rounds.tsv" 2>/dev/null
    echo "--- issues filed in the last 24h: $(awk -v t=$(( $(date +%s) - 86400 )) -F'\t' '$1 > t' "$STATE/filed/created.tsv" 2>/dev/null | wc -l)"
    tail -n 5 "$STATE/filed/created.tsv" 2>/dev/null | cut -f3,4
    echo "--- gate rejections (last 5)"; grep -E '^\[' "$STATE/gate-rejections.log" 2>/dev/null | tail -n 5
    echo "--- supervisor log"; journalctl -u "$UNIT" -n 8 --no-pager -o cat 2>/dev/null ;;
  *) sed -n '2,14p' "$0" >&2; exit 2 ;;
esac
