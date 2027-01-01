# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_real_servers.py
# shellcheck shell=sh
# Param: INSTANCES     - space-separated addresses of all instances, in the order of their numbers
# Param: ORDINAL       - number of this instance, from 0
# Param: OWN_ADDRESS   - address the programs of this pod reach their own instance by
# Param: REDIS_PORT    - Redis port
# Param: SENTINEL_PORT - Sentinel port
# Param: MASTER_NAME   - Sentinel master name
# Param: SENTINEL_USER - Redis ACL user of the Sentinels and of the keeper
# Param: PASSWORD_FILE - file holding that user's password, which is also the one of the Sentinels
# Param: ANSWER_SECONDS - seconds an instance or a Sentinel has for an answer

# shellcheck disable=SC2034  # read by the programs that load this file
NOWHERE=127.0.0.1
# shellcheck disable=SC2034  # read by the programs that load this file
UNDECIDED=1
EMPTY=2
HOLDS=3

SELF=""
PEERS=""
number=0
for address in ${INSTANCES:?}; do
  case "$address" in
    *[!0-9a-fA-F.:]*)
      echo "no address of an instance: $address" >&2
      exit 1
      ;;
  esac
  if [ "$number" = "${ORDINAL:?}" ]; then
    SELF="$address"
  else
    PEERS="$PEERS $address"
  fi
  number=$((number + 1))
done
if [ -z "$SELF" ]; then
  echo "no address for instance $ORDINAL" >&2
  exit 1
fi

call() {
  target="$1"
  target_port="$2"
  login="$3"
  shift 3
  answer=$(
    {
      printf 'AUTH %s%s\n' "$login" "$(cat "${PASSWORD_FILE:?}")"
      printf '%s\n' "$*"
    } | timeout "${ANSWER_SECONDS:?}" redis-cli -h "$target" -p "$target_port" --raw 2>/dev/null
  ) || return 1
  case "$answer" in
    OK*) printf '%s\n' "$answer" | sed -e 1d -e 's/\r$//' ;;
    *) return 1 ;;
  esac
}

ask_redis() {
  asked="$1"
  shift
  call "$asked" "${REDIS_PORT:?}" "${SENTINEL_USER:?} " "$@"
}

ask_sentinel() {
  asked="$1"
  shift
  call "$asked" "${SENTINEL_PORT:?}" "" "$@"
}

is_instance() {
  case " $INSTANCES " in
    *" $1 "*) [ -n "$1" ] ;;
    *) return 1 ;;
  esac
}

look() {
  ask_redis "$1" INFO replication persistence | awk '
    { colon = index($0, ":"); found[substr($0, 1, colon - 1)] = substr($0, colon + 1) }
    END {
      if (found["role"] == "") exit 1
      wanted = "role master_host master_port master_link_status master_sync_in_progress"
      wanted = wanted " loading aof_rewrite_in_progress aof_rewrite_scheduled slave_priority"
      wanted = wanted " master_last_io_seconds_ago master_link_down_since_seconds"
      count = split(wanted, names, " ")
      for (i = 1; i <= count; i++) printf "%s ", (found[names[i]] == "" ? "-" : found[names[i]])
      print ""
    }'
}

role_of() {
  look "$1" | awk '{ print ($1 == "master") ? "writer" : "replica" }'
}

age_said_by() {
  look "$1" | awk -v empty="$EMPTY" -v holds="$HOLDS" '
    $1 == "master" { print "writer"; next }
    $6 != 0 { print 0; next }
    $3 == empty { print "empty"; next }
    $3 == holds { split($2, part, "."); print part[2] * 65536 + part[3] * 256 + part[4]; next }
    { print 0 }
    END { if (!NR) print "silent" }'
}

named_by() {
  for asked_address in "$@"; do
    ask_sentinel "$asked_address" "SENTINEL MASTER ${MASTER_NAME:?}
SENTINEL GET-MASTER-ADDR-BY-NAME $MASTER_NAME" | awk '
      { line[NR] = $0 }
      END {
        for (i = 1; i < NR - 1; i += 2) if (line[i] == "config-epoch") print line[i + 1], line[NR - 1]
      }'
  done | sort -rn | awk 'NR == 1 { newest = $2 } END { if (NR) print NR, newest }'
}

is_switching() {
  ask_sentinel "$1" "SENTINEL MASTER ${MASTER_NAME:?}
SENTINEL GET-MASTER-ADDR-BY-NAME $MASTER_NAME" | awk '
    { line[NR] = $0 }
    END {
      for (i = 1; i < NR - 1; i += 2) if (line[i] == "ip") watched = line[i + 1]
      exit !(watched != "" && watched != line[NR - 1])
    }'
}

fail_over() {
  for asked_address in "$@"; do
    if [ "$(ask_sentinel "$asked_address" SENTINEL FAILOVER "$MASTER_NAME")" = OK ]; then
      return 0
    fi
  done
  return 1
}
