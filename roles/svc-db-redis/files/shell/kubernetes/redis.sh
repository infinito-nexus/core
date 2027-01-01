#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_real_servers.py
# Param: SCRIPTS    - folder of these scripts
# Param: REDIS_CONF - path of the configuration
set -eu

# shellcheck source=roles/svc-db-redis/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

exec redis-server "${REDIS_CONF:?}" \
  --port "$REDIS_PORT" \
  --replica-announce-ip "$SELF" \
  --replica-priority 0 \
  --replicaof "$NOWHERE" "$UNDECIDED" \
  "$@"
