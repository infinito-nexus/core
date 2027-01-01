#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_real_servers.py
# Param: SCRIPTS          - folder of these scripts
# Param: COMPLETE_FILE    - file on the volume that says its disk has held the whole data
# Param: HEARD_FILE       - file on the volume with the time this instance last heard from a writer while it held the same data
# Param: INTERVAL_SECONDS - seconds between two looks
# Param: PATIENCE         - looks until fewer than all Sentinels, a dead link, or another name for a new writer, are enough to decide
# Param: SILENCE_SECONDS  - seconds without a word from a writer after which an instance says how old its data is
# Param: QUORUM           - Sentinels that have to answer
set -u

# shellcheck source=roles/svc-db-redis/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

OLDEST=16777214
settled=no
heard=0
remembered=0
age=0
writer=""
short=0
alone=0
dead=0
handing=0
confirmed=no
replaced=0
switching=0

say() {
  printf '%s\n' "$1"
}

local_redis() {
  ask_redis "${OWN_ADDRESS:?}" "$@" >/dev/null
}

follow() {
  local_redis REPLICAOF "$1" "$2"
}

prefer() {
  if [ "$own_priority" != "$1" ]; then
    local_redis CONFIG SET replica-priority "$1"
  fi
}

is_complete() {
  [ -f "${COMPLETE_FILE:?}" ]
}

mark_complete() {
  if ! is_complete; then
    : >"$COMPLETE_FILE"
    sync "$COMPLETE_FILE"
    say "this disk holds the whole data"
  fi
}

forget() {
  settled=no
  heard=0
}

remember() {
  if [ "$heard" -lt "$remembered" ] || [ $((heard - remembered)) -ge "${PATIENCE:?}" ]; then
    printf '%s\n' "$heard" >"${HEARD_FILE:?}.tmp"
    sync "$HEARD_FILE.tmp"
    mv "$HEARD_FILE.tmp" "$HEARD_FILE"
    remembered="$heard"
  fi
}

find_age() {
  last=0
  if [ -s "${HEARD_FILE:?}" ]; then
    read -r last <"$HEARD_FILE"
  fi
  case "$last" in
    "" | *[!0-9]*) last=0 ;;
  esac
  age=$((now - last))
  if [ "$age" -lt "-${SILENCE_SECONDS:?}" ] || [ "$age" -gt "$OLDEST" ]; then
    age="$OLDEST"
  elif [ "$age" -lt 1 ]; then
    age=1
  fi
}

say_age() {
  place="127.$((age / 65536)).$((age / 256 % 256)).$((age % 256))"
  if [ "$own_port" != "$HOLDS" ]; then
    say "this disk holds data that is $age seconds old"
  fi
  case "$own_down" in
    -*) follow "$place" "$HOLDS" ;;
    *)
      local_redis "MULTI
REPLICAOF NO ONE
REPLICAOF $place $HOLDS
EXEC"
      ;;
  esac
}

open() {
  mark_complete
  say "opening as the writer: $1"
  follow NO ONE
}

look_around() {
  all_empty=yes
  newest=yes
  writer_open=no
  for peer in $PEERS; do
    said=$(age_said_by "$peer")
    [ "$said" != empty ] || continue
    all_empty=no
    case "$said" in
      silent) [ "$peer" = "$writer" ] || newest=no ;;
      writer)
        newest=no
        [ "$peer" != "$writer" ] || writer_open=yes
        ;;
      *) [ "$age" -le $((said + PATIENCE)) ] || newest=no ;;
    esac
  done
}

watch_link() {
  if [ "$own_sync" = 1 ]; then
    forget
  elif [ "$own_link" != up ]; then
    settled=no
  elif [ "$own_rewrite" = 0 ] && [ "$own_scheduled" = 0 ]; then
    settled=yes
  fi
  if [ "$settled" = yes ]; then
    heard=$((now - own_heard))
    mark_complete
    remember
  fi
  if [ $((now - heard)) -lt "$SILENCE_SECONDS" ]; then
    prefer 100
    dead=0
    return
  fi
  prefer 0
  if [ "$own_sync" = 1 ] || { [ "$own_link" = up ] && [ "$own_heard" -lt "$SILENCE_SECONDS" ]; }; then
    dead=0
    return
  fi
  dead=$((dead + 1))
  if [ "$dead" -gt "$PATIENCE" ]; then
    dead=0
    [ "$(role_of "$own_host")" != writer ] || return
    if is_complete; then
      say "the writer $own_host does not answer"
      follow "$NOWHERE" "$UNDECIDED"
    else
      say "the writer $own_host does not answer and this disk holds no data"
      follow "$NOWHERE" "$EMPTY"
    fi
  fi
}

found_or_wait() {
  if { is_complete || [ "$ORDINAL" = 0 ]; } && [ "$all_empty" = yes ]; then
    alone=$((alone + 1))
  else
    alone=0
  fi
  if [ "$alone" -ge 2 ]; then
    alone=0
    open "all others say that they hold no data"
    return 0
  fi
  return 1
}

free_sentinel() {
  if [ "$writer_open" = yes ] || ! is_switching "$OWN_ADDRESS"; then
    switching=0
    return
  fi
  if [ "$switching" = 0 ]; then
    switching="$now"
  fi
  if [ $((now - switching)) -ge "$SILENCE_SECONDS" ]; then
    switching=0
    say "the Sentinel of this pod waits for a writer that does not answer and starts again"
    ask_sentinel "$OWN_ADDRESS" SHUTDOWN
  fi
}

decide() {
  forget
  # shellcheck disable=SC2086
  named=$(named_by $INSTANCES)
  answers="${named%% *}"
  writer="${named#* }"
  if [ "${answers:-0}" -lt "${QUORUM:?}" ] || ! is_instance "$writer"; then
    writer=""
  fi
  find_age
  look_around
  free_sentinel
  if is_complete; then
    say_age
  elif [ "$own_port" != "$EMPTY" ]; then
    follow "$NOWHERE" "$EMPTY"
  fi
  if is_complete && [ "$newest" = yes ]; then
    prefer $((100 + age))
  else
    prefer 0
  fi
  if found_or_wait; then
    return
  fi
  if [ -z "$writer" ]; then
    short=0
    return
  fi
  if [ "$answers" -lt "$number" ] && [ "$short" -lt "$PATIENCE" ]; then
    short=$((short + 1))
    return
  fi
  if [ "$writer" != "$SELF" ]; then
    if [ "$writer_open" = yes ]; then
      say "following $writer"
      follow "$writer" "$REDIS_PORT"
    fi
  elif is_complete; then
    open "the Sentinels name this instance"
  else
    handing=$((handing + 1))
    if [ "$handing" -ge "$PATIENCE" ]; then
      handing=0
      # shellcheck disable=SC2086
      if fail_over $INSTANCES; then
        say "the Sentinels name this instance, which holds no data, and pick another one now"
      fi
    fi
  fi
}

stand() {
  if ! is_complete; then
    say "closing: this disk holds no data"
    follow "$NOWHERE" "$EMPTY"
    return
  fi
  prefer 0
  # shellcheck disable=SC2086
  named=$(named_by $INSTANCES)
  answers="${named%% *}"
  named="${named#* }"
  if [ "${answers:-0}" -lt "${QUORUM:?}" ] || ! is_instance "$named"; then
    return
  fi
  if [ "$named" = "$SELF" ]; then
    confirmed=yes
    replaced=0
    return
  fi
  replaced=$((replaced + 1))
  if [ "$confirmed" = yes ] || [ "$replaced" -gt "$PATIENCE" ]; then
    say "closing: the Sentinels name $named"
    follow "$NOWHERE" "$UNDECIDED"
  fi
}

tick() {
  own=$(look "$OWN_ADDRESS") || return
  now=$(date +%s)
  read -r own_role own_host own_port own_link own_sync own_loading own_rewrite own_scheduled own_priority own_heard own_down <<EOF
$own
EOF
  if [ "$own_role" != master ]; then
    confirmed=no
    replaced=0
  fi
  if [ "$own_loading" != 0 ]; then
    forget
    [ "$own_role" = master ] || prefer 0
  elif [ "$own_role" = master ]; then
    forget
    switching=0
    stand
  elif [ "$own_port" -le "$HOLDS" ]; then
    decide
  else
    short=0
    switching=0
    watch_link
  fi
}

trap 'exit 0' TERM INT
while :; do
  tick
  sleep "${INTERVAL_SECONDS:?}" &
  wait $!
done
