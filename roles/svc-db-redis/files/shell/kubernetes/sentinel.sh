#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_real_servers.py
# Param: SCRIPTS          - folder of these scripts
# Param: SENTINEL_CONF    - path of the writable Sentinel configuration
# Param: QUORUM           - Sentinels that have to agree
# Param: DOWN_AFTER_MS    - down-after-milliseconds
# Param: FAILOVER_MS      - failover-timeout
# Param: PARALLEL_SYNCS   - parallel-syncs
# Param: INTERVAL_SECONDS - seconds between two looks for a writer
set -eu

# shellcheck source=roles/svc-db-redis/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

conf="${SENTINEL_CONF:?}"
places="$conf.addresses"
umask 077
mkdir -p "$(dirname "$conf")"
touch "$conf" "$places"

awk -v now="$INSTANCES" '
  FILENAME == ARGV[1] { count = split($0, before, " "); next }
  FNR == 1 { split(now, after, " "); for (i = 1; i <= count; i++) moved[before[i]] = after[i] }
  { for (i = 1; i <= NF; i++) if ($i in moved) $i = moved[$i]; print }
' "$places" "$conf" >"$conf.tmp"
printf '%s\n' "$INSTANCES" >"$places.tmp"
sync "$conf.tmp" "$places.tmp"
mv "$conf.tmp" "$conf"
mv "$places.tmp" "$places"

find_writer() {
  # shellcheck disable=SC2086
  told=$(named_by $PEERS)
  told="${told#* }"
  if is_instance "$told"; then
    printf '%s\n' "$told"
    return
  fi
  for address in $INSTANCES; do
    if [ "$(role_of "$address")" = writer ]; then
      printf '%s\n' "$address"
    fi
  done
}

writer=$(awk -v name="$MASTER_NAME" '$1 == "sentinel" && $2 == "monitor" && $3 == name { print $4 }' "$conf" | tail -n 1)
trap 'exit 0' TERM INT
while ! is_instance "$writer"; do
  sleep "${INTERVAL_SECONDS:?}" &
  wait $!
  writer=$(find_writer)
done
trap - TERM INT

{
  printf 'port %s\n' "$SENTINEL_PORT"
  printf 'requirepass %s\n' "$(cat "$PASSWORD_FILE")"
  printf 'dir %s\n' "$(dirname "$conf")"
  printf 'sentinel announce-ip %s\n' "$SELF"
  printf 'sentinel announce-port %s\n' "$SENTINEL_PORT"
  printf 'sentinel monitor %s %s %s %s\n' "$MASTER_NAME" "$writer" "$REDIS_PORT" "${QUORUM:?}"
  printf 'sentinel auth-user %s %s\n' "$MASTER_NAME" "$SENTINEL_USER"
  printf 'sentinel auth-pass %s %s\n' "$MASTER_NAME" "$(cat "$PASSWORD_FILE")"
  printf 'sentinel down-after-milliseconds %s %s\n' "$MASTER_NAME" "${DOWN_AFTER_MS:?}"
  printf 'sentinel failover-timeout %s %s\n' "$MASTER_NAME" "${FAILOVER_MS:?}"
  printf 'sentinel parallel-syncs %s %s\n' "$MASTER_NAME" "${PARALLEL_SYNCS:?}"
  for address in $INSTANCES; do
    if [ "$address" != "$writer" ]; then
      printf 'sentinel known-replica %s %s %s\n' "$MASTER_NAME" "$address" "$REDIS_PORT"
    fi
  done
  awk '$1 == "sentinel" && $2 ~ /^(myid|current-epoch|config-epoch|leader-epoch|known-sentinel)$/' "$conf"
} >"$conf.tmp"
sync "$conf.tmp"
mv "$conf.tmp" "$conf"

exec redis-server "$conf" --sentinel "$@"
