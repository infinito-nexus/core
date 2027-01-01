#!/bin/sh
# Param: SENTINEL_SELF          - service name this Sentinel announces itself by
# Param: SENTINEL_PEERS         - space-separated service names of the other Sentinels
# Param: SENTINEL_INSTANCES     - space-separated service names of the current Redis instances
# Param: SENTINEL_MASTER_NAME   - Sentinel master name
# Param: SENTINEL_BOOTSTRAP     - instance service that is master on a fresh cluster
# Param: SENTINEL_AUTH_USER     - Redis ACL user Sentinel logs in as
# Param: SENTINEL_PASSWORD_FILE - file holding that user's password; also the Sentinels' own requirepass
# Param: SENTINEL_CONF          - path of the writable Sentinel config
# Param: SENTINEL_QUORUM        - quorum
# Param: SENTINEL_DOWN_AFTER_MS - down-after-milliseconds
# Param: SENTINEL_FAILOVER_MS   - failover-timeout
# Param: SENTINEL_PARALLEL_SYNCS - parallel-syncs
# Param: SENTINEL_PORT          - Sentinel port
# Param: REDIS_PORT             - Redis port
# Param: SENTINEL_PEER_WAIT_S   - seconds a restarting Sentinel keeps asking its peers for the current master
set -eu

: "${SENTINEL_SELF:?}" "${SENTINEL_MASTER_NAME:?}" "${SENTINEL_BOOTSTRAP:?}"
: "${SENTINEL_AUTH_USER:?}" "${SENTINEL_PASSWORD_FILE:?}" "${SENTINEL_CONF:?}"
name="$SENTINEL_MASTER_NAME"
port="${SENTINEL_PORT:?}"
redis_port="${REDIS_PORT:?}"
conf="$SENTINEL_CONF"
password=$(cat "$SENTINEL_PASSWORD_FILE")
REDISCLI_AUTH="$password"
export REDISCLI_AUTH

touch "$conf"

instances=" ${SENTINEL_INSTANCES:?} "
sentinels=" $SENTINEL_SELF ${SENTINEL_PEERS?} "

ask() {
  timeout 3 redis-cli -h "$1" -p "$port" --raw SENTINEL "$2" "$name" 2>/dev/null
}

# Returns: per peer that answers the number of the last failover it knows and the master it names
peer_answers() {
  for peer in ${SENTINEL_PEERS?}; do
    epoch=$(ask "$peer" MASTER | awk 'field == "config-epoch" { print $1 } { field = $1 }')
    [ -n "$epoch" ] || continue
    ask "$peer" get-master-addr-by-name | awk -F. -v epoch="$epoch" -v instances="$instances" '
      NR == 1 && $1 ~ /^[A-Za-z0-9_-]+$/ && index(instances, " " $1 " ") { print epoch, $1 }'
  done
}

remembered() {
  awk -v key="$1" -v n="$name" '$1 == "sentinel" && $2 == key && $3 == n { print $4 }' "$conf" | tail -1
}

saved=$(remembered monitor)
saved_epoch=$(remembered config-epoch)
case "$instances" in *" $saved "*) ;; *) saved="" ;; esac
answers=$(peer_answers)
if [ -z "$answers" ] && [ -n "$saved" ]; then
  deadline=$(($(date +%s) + ${SENTINEL_PEER_WAIT_S:?}))
  while [ -z "$answers" ] && [ "$(date +%s)" -lt "$deadline" ]; do
    sleep 2
    answers=$(peer_answers)
  done
fi
newest=$(echo "${answers:-0 $SENTINEL_BOOTSTRAP}" | sort | uniq -c | sort -k2,2nr -k1,1nr | awk 'NR == 1 { print $2, $3 }')
epoch="${newest% *}"
master="${newest#* }"
if [ -n "$saved" ] && { [ -z "$answers" ] || [ "${saved_epoch:-0}" -gt "$epoch" ]; }; then
  epoch="${saved_epoch:-0}"
  master="$saved"
fi

{
  printf 'port %s\n' "$port"
  printf 'requirepass %s\n' "$password"
  printf 'dir %s\n' "$(dirname "$conf")"
  printf 'sentinel resolve-hostnames yes\n'
  printf 'sentinel announce-hostnames yes\n'
  printf 'sentinel announce-ip %s\n' "$SENTINEL_SELF"
  printf 'sentinel monitor %s %s %s %s\n' "$name" "$master" "$redis_port" "${SENTINEL_QUORUM:?}"
  printf 'sentinel config-epoch %s %s\n' "$name" "$epoch"
  printf 'sentinel auth-user %s %s\n' "$name" "$SENTINEL_AUTH_USER"
  printf 'sentinel auth-pass %s %s\n' "$name" "$password"
  printf 'sentinel down-after-milliseconds %s %s\n' "$name" "${SENTINEL_DOWN_AFTER_MS:?}"
  printf 'sentinel failover-timeout %s %s\n' "$name" "${SENTINEL_FAILOVER_MS:?}"
  printf 'sentinel parallel-syncs %s %s\n' "$name" "${SENTINEL_PARALLEL_SYNCS:?}"
  awk -v instances="$instances" -v sentinels="$sentinels" -v master="$master" '
    $1 != "sentinel" { next }
    $2 ~ /^(myid|current-epoch|leader-epoch)$/ { print; next }
    { split($4, host, ".") }
    $2 == "known-replica" && host[1] != master && index(instances, " " host[1] " ") { print; next }
    $2 == "known-sentinel" && index(sentinels, " " host[1] " ") { print }
  ' "$conf"
} >"$conf.tmp"
mv "$conf.tmp" "$conf"

exec redis-server "$conf" --sentinel
