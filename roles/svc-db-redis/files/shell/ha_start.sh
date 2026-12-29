#!/bin/sh
# Param: REDIS_HA_SELF         - service name this instance announces itself by
# Param: REDIS_HA_BOOTSTRAP     - service name of the instance that is master on a fresh cluster
# Param: REDIS_HA_MASTER_NAME   - Sentinel master name
# Param: REDIS_HA_INSTANCES     - space-separated service names of all Redis instances
# Param: REDIS_HA_SENTINELS     - space-separated Sentinel service names
# Param: REDIS_HA_INCLUDE       - path of the Ansible-owned include file
# Param: REDIS_HA_CONF          - path of the writable main config in the data directory of Redis, seeded when absent
# Param: REDIS_HA_PORT          - Redis port
# Param: REDIS_HA_SENTINEL_PORT - Sentinel port
# Param: REDIS_HA_SENTINEL_PASSWORD_FILE - file holding the Sentinels' requirepass
# Param: REDIS_PASSWORD         - password of the default user of this instance
set -eu

: "${REDIS_HA_SELF:?}" "${REDIS_HA_BOOTSTRAP:?}" "${REDIS_HA_MASTER_NAME:?}"
: "${REDIS_HA_INCLUDE:?}" "${REDIS_HA_CONF:?}" "${REDIS_HA_INSTANCES:?}" "${REDIS_PASSWORD:?}"
port="${REDIS_HA_PORT:?}"
sentinel_port="${REDIS_HA_SENTINEL_PORT:?}"
conf="$REDIS_HA_CONF"
data=$(dirname "$conf")
partial="$data/.infinito-ha-partial"
behind="$data/.infinito-ha-behind"
REDISCLI_AUTH=$(cat "${REDIS_HA_SENTINEL_PASSWORD_FILE:?}")
export REDISCLI_AUTH

here() {
  REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -p "$port" "$@" 2>/dev/null
}

ask() {
  timeout 3 redis-cli -h "$1" -p "$sentinel_port" --raw SENTINEL "$2" "$REDIS_HA_MASTER_NAME" 2>/dev/null
}

# Returns: per Sentinel that answers the number of the last failover it knows and the master it names
sentinel_answers() {
  for sentinel in ${REDIS_HA_SENTINELS?}; do
    epoch=$(ask "$sentinel" MASTER | awk 'field == "config-epoch" { print $1 } { field = $1 }')
    [ -n "$epoch" ] || continue
    ask "$sentinel" get-master-addr-by-name | awk -F. -v epoch="$epoch" -v instances=" $REDIS_HA_INSTANCES " '
      NR == 1 && $1 ~ /^[A-Za-z0-9_-]+$/ && index(instances, " " $1 " ") { print epoch, $1 }'
  done
}

# Param: 1 - what sentinel_answers returned
# Returns: the named masters, that of the last failover first, then the one most Sentinels name
named_masters() {
  echo "$1" | sort | uniq -c |
    awk -v self="$REDIS_HA_SELF" 'NF == 3 { print $2, 2 * $1 - ($3 == self), $3 }' |
    sort -k1,1nr -k2,2nr | awk '{ print $3 }'
}

# Param: 1 - what sentinel_answers returned
most_sentinels_answered() {
  [ $((2 * $(echo "$1" | grep -c .))) -gt "$(echo "$REDIS_HA_SENTINELS" | wc -w)" ]
}

# Returns: the instance whose writes this copy held last
last_master() {
  if [ -s "$behind" ]; then
    cat "$behind"
  elif [ -f "$conf" ]; then
    awk -v leader="$REDIS_HA_SELF" 'tolower($1) == "replicaof" { split($2, host, "."); leader = host[1] } END { print leader }' "$conf"
  else
    echo "$REDIS_HA_SELF"
  fi
}

# Param: 1 - what sentinel_answers returned
# Returns: the master of the last failover, nothing while too few Sentinels answer
agreed_master() {
  if most_sentinels_answered "$1"; then named_masters "$1" | head -1; fi
}

# Param: 1 - what agreed_master returned
# Returns: 0 when no failover passed this copy by
is_up_to_date() {
  [ -n "$1" ] && { [ "$1" = "$REDIS_HA_SELF" ] || [ "$1" = "$(last_master)" ]; }
}

# Param: 1 - what agreed_master returned
follows() {
  [ -n "$1" ] &&
    [ "$(here INFO replication | tr -d '\r' | awk -F'[:.]' '$1 == "master_host" { print $2 }')" = "$1" ]
}

is_running() {
  [ -n "$(timeout 3 env -u REDISCLI_AUTH redis-cli -h "$1" -p "$port" PING 2>/dev/null)" ]
}

holds_data() {
  [ ! -e "$partial" ] &&
    { [ -s "$data/appendonly.aof" ] || [ -n "$(ls -A "$data/appendonlydir" 2>/dev/null)" ]; }
}

founds_the_cluster() {
  [ ! -s "$data/dump.rdb" ] || return 1
  for sentinel in ${REDIS_HA_SENTINELS?}; do
    ask "$sentinel" MASTER | tr '\n' ' ' |
      grep -q " ip $REDIS_HA_SELF port .* num-slaves 0 " || return 1
  done
  for instance in $REDIS_HA_INSTANCES; do
    if [ "$instance" != "$REDIS_HA_SELF" ] && is_running "$instance"; then return 1; fi
  done
}

# Returns: 0 when Redis may start here without data, with the instance to follow in `master`
may_start_empty() {
  for master in $(named_masters "$(sentinel_answers)"); do
    if [ "$master" = "$REDIS_HA_SELF" ]; then
      founds_the_cluster
      return
    fi
    if is_running "$master"; then return 0; fi
  done
  return 1
}

# Param: 1 - pattern of the line that says this instance is in line with a master
copy_is_complete() {
  here INFO | tr -d '\r' |
    grep -cxE "$1"'|aof_rewrite_in_progress:0|aof_rewrite_scheduled:0|aof_last_bgrewrite_status:ok' |
    grep -qx 4
}

# Param: 1 - 100 to lead as usual, 0 never to lead
prefer() {
  [ "$(here CONFIG SET replica-priority "$1")" = OK ]
}

finish_first_copy() {
  while sleep 1 && kill -0 $$ 2>/dev/null; do
    if copy_is_complete 'role:master|master_link_status:up' && prefer 100; then
      rm "$partial"
      return
    fi
  done
}

catch_up() {
  while sleep 1 && kill -0 $$ 2>/dev/null; do
    leader=$(agreed_master "$(sentinel_answers)")
    if [ ! -e "$behind" ] || is_up_to_date "$leader" ||
      { follows "$leader" && copy_is_complete master_link_status:up; }; then
      if prefer 100 && [ "$(here CONFIG REWRITE)" = OK ]; then
        rm -f "$behind"
        return
      fi
    elif [ -n "$leader" ] && ! prefer 0; then
      echo "ha_start: Redis does not take its priority yet: trying again" >&2
    fi
  done
}

if holds_data; then
  answers=$(sentinel_answers)
  master=$(named_masters "$answers" | head -1)
  if [ "$master" != "$REDIS_HA_SELF" ] && ! most_sentinels_answered "$answers"; then master=""; fi
  empty=""
  if is_up_to_date "$(agreed_master "$answers")"; then
    rm -f "$behind"
  else
    last=$(last_master)
    echo "$last" >"$behind"
  fi
else
  empty=1
  rm -f "$behind"
  if ! may_start_empty; then
    echo "ha_start: no data here and no running master to copy it from: waiting for the Sentinels" >&2
    if [ -s "$data/dump.rdb" ]; then
      echo "ha_start: Redis would not read $data/dump.rdb, because append-only files are on: founding no new cluster beside it" >&2
    fi
    trap 'exit 143' TERM
    until sleep 2 && may_start_empty; do :; done
  fi
fi

if [ ! -f "$conf" ]; then
  leader="${master:-$REDIS_HA_BOOTSTRAP}"
  {
    printf 'include %s\n' "$REDIS_HA_INCLUDE"
    if [ "$leader" != "$REDIS_HA_SELF" ]; then
      printf 'replicaof %s %s\n' "$leader" "$port"
    fi
  } >"$conf"
fi

awk -v inc="$REDIS_HA_INCLUDE" '
  BEGIN {
    while ((getline line < inc) > 0) {
      n = split(line, f, " ")
      if (n > 0 && f[1] !~ /^#/) owned[tolower(f[1])] = 1
    }
    owned["replica-priority"] = 1
    print "include " inc
  }
  {
    n = split($0, f, " ")
    key = (n > 0) ? tolower(f[1]) : ""
    if (key == "include" || (key in owned)) next
    print
  }
' "$conf" >"$conf.tmp"
mv "$conf.tmp" "$conf"

if [ -z "$master" ]; then
  set --
elif [ "$master" = "$REDIS_HA_SELF" ]; then
  set -- --replicaof no one
else
  set -- --replicaof "$master" "$port"
fi

if [ -n "$empty" ] && [ "$master" = "$REDIS_HA_SELF" ]; then
  rm -f "$partial"
elif [ -n "$empty" ]; then
  : >"$partial"
  set -- "$@" --replica-priority 0
  finish_first_copy &
elif [ -e "$behind" ]; then
  if most_sentinels_answered "$answers"; then
    echo "ha_start: the Sentinels name $master, but the data here is that of $last: this instance does not lead before it has copied the newer writes" >&2
    set -- "$@" --replica-priority 0
  fi
  catch_up &
fi

exec redis-server "$conf" --port "$port" --replica-announce-ip "$REDIS_HA_SELF" "$@"
