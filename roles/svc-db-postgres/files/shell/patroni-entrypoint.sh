#!/bin/sh
# nocheck: mirrored-unit-test - starts Patroni as another user inside the engine image; utils/failover runs it on a live cluster
# Param: $1 - mounted patroni.yml secret (root-owned, 0400)
# Param: $2 - postgres-owned copy Patroni and patronictl read
# Param: DB_REPLICATION_SUBNET - CIDR of the engine-internal overlay pg_hba admits replication from
# Param: DB_POSTGRES_PORT / DB_PATRONI_API_PORT - ports advertised to the peers
# Param: DB_BOOTSTRAP_ALLOWED - "true" only on the instance that may initdb a new cluster; any other empty
#        member waits for an initialized cluster
# Param: DB_BOOTSTRAP_GRACE - seconds an empty bootstrap instance leaves peers with data to claim the cluster
# Param: DB_PEERS - service names of the other instances; a database one of them runs is never founded over
# Param: DB_OS_USER / DB_OS_GID - image user and group id that own PGDATA and run Patroni
set -e
# shellcheck disable=SC2046 # hostname -I prints one address per word, each a separate argument
address=$(python3 -c 'import ipaddress, sys; net = ipaddress.ip_network(sys.argv[1]); print(next(a for a in sys.argv[2:] if ipaddress.ip_address(a) in net))' "${DB_REPLICATION_SUBNET:?}" $(hostname -I))
export PATRONI_POSTGRESQL_CONNECT_ADDRESS="${address}:${DB_POSTGRES_PORT:?}"
export PATRONI_RESTAPI_CONNECT_ADDRESS="${address}:${DB_PATRONI_API_PORT:?}"
install -o "${DB_OS_USER:?}" -g "${DB_OS_GID:?}" -m 0600 "${1:?}" "${2:?}"
mkdir -p "${PGDATA:?}"
chown "${DB_OS_USER}:${DB_OS_GID}" "$(dirname "$PGDATA")" "$PGDATA"
chmod 0700 "$PGDATA"
pid="$PGDATA/postmaster.pid"
if [ -f "$pid" ] && [ ! -s "$pid" ]; then rm -f "$pid"; fi
peer_runs_a_database() {
  for peer in ${DB_PEERS:?}; do
    answer=0
    pg_isready -q -h "$peer" -p "$DB_POSTGRES_PORT" -t 3 || answer=$?
    if [ "$answer" -lt 2 ]; then return 0; fi
  done
  return 1
}
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  founding="${DB_BOOTSTRAP_ALLOWED:-false}"
  if [ "$founding" = "true" ]; then
    until gosu "$DB_OS_USER" patronictl -c "$2" list 2>/dev/null | head -n 1 | grep -q 'Cluster: '; do
      echo "patroni-entrypoint: waiting for the coordination store before founding a cluster" >&2
      sleep 5
    done
    sleep "${DB_BOOTSTRAP_GRACE:?}"
    if peer_runs_a_database; then
      echo "patroni-entrypoint: another instance already runs a database, so this one clones it" >&2
      founding=false
    fi
  fi
  if [ "$founding" != "true" ]; then
    until gosu "$DB_OS_USER" patronictl -c "$2" list 2>/dev/null | head -n 1 | grep -qE 'Cluster: [^ ]+ \([0-9]+\)'; do
      echo "patroni-entrypoint: waiting for an initialized cluster before cloning" >&2
      sleep 5
    done
  fi
fi
exec gosu "$DB_OS_USER" patroni "$2"
