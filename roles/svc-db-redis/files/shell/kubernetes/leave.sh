#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_real_servers.py
# Param: SCRIPTS       - folder of these scripts
# Param: LEAVE_SECONDS - seconds a writer has to hand over before it ends
# Param: LEAVE_TRIES   - looks after which a writer without a replica ends at once
# Param: PAUSE_MS      - milliseconds it takes no write while the replicas catch up
set -u

# shellcheck source=roles/svc-db-redis/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

is_writer() {
  [ "$(role_of "${OWN_ADDRESS:?}")" = writer ]
}

replicas_have_all() {
  ask_redis "$OWN_ADDRESS" INFO replication | awk -F: '
    $1 == "master_repl_offset" { written = $2 }
    $1 ~ /^slave[0-9]+$/ && /state=online/ {
      online++
      split($0, parts, "offset=")
      split(parts[2], number, ",")
      copied[online] = number[1]
    }
    END {
      if (!online) exit 2
      for (i = 1; i <= online; i++) if (copied[i] + 0 < written + 0) exit 1
      exit 0
    }'
}

deadline=$(($(date +%s) + ${LEAVE_SECONDS:?}))
handed=no
lonely=0
while is_writer && [ "$(date +%s)" -lt "$deadline" ]; do
  ask_redis "$OWN_ADDRESS" CLIENT PAUSE "${PAUSE_MS:?}" WRITE >/dev/null
  if [ "$handed" = no ]; then
    replicas_have_all
    have=$?
    # shellcheck disable=SC2086
    if [ "$have" = 0 ] && fail_over $PEERS; then
      handed=yes
    elif [ "$have" = 2 ]; then
      lonely=$((lonely + 1))
      [ "$lonely" -lt "${LEAVE_TRIES:?}" ] || break
    fi
  else
    # shellcheck disable=SC2086
    next=$(named_by $PEERS)
    next="${next#* }"
    if is_instance "$next" && [ "$next" != "$SELF" ]; then
      ask_redis "$OWN_ADDRESS" REPLICAOF "$next" "$REDIS_PORT" >/dev/null
      break
    fi
  fi
  sleep 0.2
done
