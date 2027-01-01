#!/usr/bin/env bash
# Param: MARIADB_HA_BOOTSTRAP  1 on the founder: it may create a new database once every other instance is empty too
# Param: MARIADB_HA_FOUNDER    host id of the founder where all instances get the same environment; its new database is complete as soon as the server runs
# Param: MARIADB_HA_FAILED_STARTS  so many starts in a row whose server ended before it answered make the instance ask a peer for a new copy, once at each further start; without it the copy stays
# Param: MARIADB_SEED_PORT     port an empty or diverged instance receives its seed stream on
# Param: ELECTOR_MARIADB_LOCAL_USER - image user the seed tools and the elector run as, also their unix_socket SQL login
# Param: ELECTOR_*             options of the writer elector (python -m infinito_elector); without ELECTOR_HOST_ID the stock entrypoint runs (standalone form)
set -euo pipefail

if [ -z "${ELECTOR_HOST_ID:-}" ]; then
  exec docker-entrypoint.sh "$@"
fi

os_user="${ELECTOR_MARIADB_LOCAL_USER:?}"
as_user=()
if [ "$(id -u)" = 0 ]; then
  as_user=(gosu "$os_user")
fi
datadir=/var/lib/mysql
ready="${datadir}/.infinito-ha-ready"
recovered="${datadir}/.infinito-ha-recovered"
reseed="${datadir}/.infinito-ha-reseed"
partial="${datadir}/.infinito-ha-partial"
failed="${datadir}/.infinito-ha-failed-starts"
alone="${datadir}/.infinito-ha-alone"
db=""
elector=""
is_founder=""
founded=""
keeping=()

semi_sync_master() {
  "${as_user[@]}" mariadb --no-defaults --user="$os_user" --socket="${ELECTOR_MARIADB_SOCKET:?}" \
    --connect-timeout=2 -N -B -e 'SELECT @@GLOBAL.rpl_semi_sync_master_enabled' 2>/dev/null
}

stop_db() {
  local master
  master="$(semi_sync_master || echo unknown)"
  case "$master" in
    0 | OFF)
      kill -TERM "$db" || true # nocheck: shell-or-true -- mariadbd may already have exited
      ;;
    *)
      echo "infinito-ha: semi-sync master is '${master}'; killing mariadbd so recovery drops unacknowledged writes" >&2
      case "$master" in 1 | ON) touch "$recovered" ;; esac
      kill -KILL "$db" || true # nocheck: shell-or-true -- mariadbd may already have exited
      ;;
  esac
  wait "$db" || true # nocheck: shell-or-true -- the exit code of a stopped mariadbd is irrelevant here
}

shutdown() {
  if [ -n "$elector" ] && kill -0 "$elector" 2>/dev/null; then
    kill -TERM "$elector" || true # nocheck: shell-or-true -- the elector may already have exited
    wait "$elector" || true # nocheck: shell-or-true -- the elector's exit code is irrelevant on shutdown
  fi
  if [ -n "$db" ] && kill -0 "$db" 2>/dev/null; then
    stop_db
  fi
  exit "${1:-0}"
}
trap 'shutdown 0' TERM INT

exec 9>"${datadir}/.instance.lock"
if ! flock -x -n 9; then
  echo "infinito-ha: waiting for the previous instance to release ${datadir}" >&2
  flock -x 9
fi

starts_that_failed() {
  if [ -n "${MARIADB_HA_FAILED_STARTS:-}" ] && [ -e "$failed" ]; then
    wc -l <"$failed"
  else
    echo 0
  fi
}

contents=(find "$datadir" -mindepth 1 -maxdepth 1 ! -name .instance.lock ! -name lost+found)
request=()
asks_once=""
if [ -e "$partial" ]; then
  echo "infinito-ha: an earlier creation or seed broke off; its files do not count as data" >&2
  request=(request)
elif [ ! -d "${datadir}/mysql" ]; then
  unknown="$("${contents[@]}" ! -name '.infinito-ha-*' -printf '%f\0' | xargs -0r printf '%q ')"
  if [ -n "$unknown" ]; then
    echo "infinito-ha: ${datadir} holds no database, but it is not empty: ${unknown}" >&2
    echo "infinito-ha: put the missing files back, or move these away to have a peer seed this instance" >&2
    exit 1
  fi
  echo "infinito-ha: empty data directory" >&2
  request=(request)
elif [ -e "$reseed" ]; then
  echo "infinito-ha: this copy diverged from the writer; keeping it until a peer donates a seed" >&2
  request=(request diverged)
elif [ "$(starts_that_failed)" -ge "${MARIADB_HA_FAILED_STARTS:-1}" ]; then
  echo "infinito-ha: the server of this copy ended $(starts_that_failed) times before it answered; asking the peers for a seed" >&2
  request=(request diverged)
  asks_once=1
fi

donor=""
if [ "${#request[@]}" -gt 0 ]; then
  if [ -z "$asks_once" ]; then
    rm -f "$ready"
  fi
  if [ "${MARIADB_HA_BOOTSTRAP:-}" = "1" ] || [ "${MARIADB_HA_FOUNDER:-}" = "$ELECTOR_HOST_ID" ]; then
    is_founder=1
  fi
  if [ -n "$is_founder" ] && [ "${#request[@]}" = 1 ]; then
    request+=(founder)
  fi
  asked_at=""
  while true; do
    rc=0
    answer="$("${as_user[@]}" python3 -m infinito_elector.mariadb_seed "${request[@]}" ${asked_at:+"$asked_at"})" || rc=$?
    case "$rc" in
      0 | 5) break ;;
      75) ;;
      *)
        echo "infinito-ha: asking for a seed broke off with exit code ${rc}" >&2
        exit "$rc"
        ;;
    esac
    asked_at="$answer"
    echo "infinito-ha: no peer can donate a seed yet" >&2
    if [ -n "$asks_once" ]; then
      request=()
      if "${as_user[@]}" python3 -m infinito_elector.mariadb_seed alone; then
        touch "$alone"
      fi
      break
    fi
    sleep 10
  done
fi
if [ "${#request[@]}" -gt 0 ]; then
  touch "$partial"
  "${contents[@]}" ! -name "$(basename "$partial")" -exec rm -rf {} +
  if [ "$(id -u)" = 0 ]; then
    chown "${os_user}:" "$datadir"
  fi
  if [ "$rc" = 5 ]; then
    founded="${MARIADB_HA_FOUNDER:-}"
    echo "infinito-ha: no other instance holds data; creating a new database" >&2
  else
    donor="$answer"
    echo "infinito-ha: ${donor} streams the seed to port ${MARIADB_SEED_PORT}" >&2
    "${as_user[@]}" python3 "${ELECTOR_SEED_RELAY:?}" recv "${MARIADB_SEED_PORT}" "${ELECTOR_REPLICATION_PASSWORD_FILE:?}" 600 | "${as_user[@]}" mbstream -x -C "$datadir"
    "${as_user[@]}" mariadb-backup --prepare --target-dir="$datadir"
  fi
fi

until "${as_user[@]}" python3 -m infinito_elector.mariadb_seed withdraw; do sleep 10; done &

if [ -e "$alone" ]; then
  echo "infinito-ha: every other instance was empty; keeping the writes that waited for a replica" >&2
  keeping=(--init-rpl-role=MASTER)
fi
docker-entrypoint.sh "$@" "${keeping[@]}" &
db=$!

wait_for_networked_server() {
  until mariadb-admin --no-defaults --host=127.0.0.1 --protocol=tcp --skip-ssl ping --silent >/dev/null 2>&1; do
    if ! kill -0 "$db" 2>/dev/null; then
      if [ -n "${MARIADB_HA_FAILED_STARTS:-}" ]; then
        date -u >>"$failed"
      fi
      shutdown 1
    fi
    sleep 1
  done
  rm -f "$failed" "$alone"
}

if [ -n "$donor" ]; then
  wait_for_networked_server
  "${as_user[@]}" python3 -m infinito_elector.mariadb_seed attach "$donor"
  touch "$ready"
  echo "infinito-ha: seeded from ${donor} and attached" >&2
elif [ -e "$partial" ]; then
  wait_for_networked_server
  if [ -n "$founded" ]; then
    touch "$ready"
  fi
fi
rm -f "$partial"

while [ ! -e "$ready" ]; do
  kill -0 "$db" 2>/dev/null || shutdown 1
  sleep 2
done

wait_for_networked_server

ELECTOR_ENGINE_PID="$db" "${as_user[@]}" python3 -m infinito_elector &
elector=$!

exited=""
rc=0
wait -n -p exited "$db" "$elector" || rc=$?
if [ "$exited" = "$elector" ] && [ "$rc" = 3 ]; then
  echo "infinito-ha: former writer must recover before it follows; killing mariadbd" >&2
  kill -KILL "$db"
  exit 1
elif [ "$exited" = "$elector" ] && [ "$rc" = 4 ]; then
  echo "infinito-ha: diverged from the writer; restarting to re-seed from a peer" >&2
  touch "$reseed"
  kill -KILL "$db"
  exit 1
elif [ "$exited" = "$elector" ]; then
  echo "infinito-ha: writer elector exited rc=${rc}; stopping mariadbd" >&2
else
  echo "infinito-ha: mariadbd exited rc=${rc}; stopping the elector" >&2
fi
shutdown 1
