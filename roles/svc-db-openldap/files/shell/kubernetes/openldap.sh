#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-openldap/tests/integration/python/files/kubernetes/test_real_servers.py
# Param: SCRIPTS       - folder of these programs
# Param: LOG_LEVEL     - what the server writes down
# Param: OPEN_FILES    - how many files the server may open
# Param: LEAVE_SECONDS - how long the writer waits for another instance to have its last entry,
#                        and this program for the server to end or to take a change
# Param: ELECTOR_*     - settings of the program that picks the writer
set -euo pipefail

# shellcheck source=roles/svc-db-openldap/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

settings="${RUN_FOLDER:?}/slapd.d"
server=""
elector=""

# Arguments:
#   $1  the addresses the server listens on
start_server() {
  slapd -F "${settings}" -d "${LOG_LEVEL:?}" -h "$1" &
  server=$!
  until answers ldapi:///; do
    if ! kill -0 "${server}" 2>/dev/null; then
      say "the server did not start"
      exit 1
    fi
    sleep 0.2
  done
}

# Arguments:
#   $1  a program of this instance, or nothing. One that hangs is ended by force.
stop() {
  local ends=$((SECONDS + ${LEAVE_SECONDS:?}))
  [[ -n "$1" ]] || return 0
  kill -TERM "$1" 2>/dev/null || return 0
  while kill -0 "$1" 2>/dev/null && ((SECONDS < ends)); do
    sleep 0.2
  done
  while kill -KILL "$1" 2>/dev/null; do
    sleep 0.2
  done
  wait "$1" || return 0
}

# shellcheck disable=SC2317,SC2329  # called by the trap
change() {
  timeout "${LEAVE_SECONDS}" ldapmodify -Q -Y EXTERNAL -H ldapi:/// -f "${SCRIPTS}/$1" >/dev/null
}

# shellcheck disable=SC2317,SC2329  # called by the trap
is_held_elsewhere() {
  local host last
  last="$(own_progress)" || return 1
  for host in "${HOSTS[@]}"; do
    if [[ "${host}" != "${SELF}" ]] && covers "$(progress_at "${host}")" "${last}"; then
      return 0
    fi
  done
  return 1
}

# shellcheck disable=SC2317,SC2329  # called by the trap
hand_over() {
  local ends
  change close_writes.ldif || return 1
  ends=$((SECONDS + ${LEAVE_SECONDS:?}))
  until is_held_elsewhere || ((SECONDS >= ends)); do
    sleep 1
  done
  change refuse_instances.ldif
}

# shellcheck disable=SC2317,SC2329  # called by the trap
leave() {
  trap '' TERM INT
  if [[ -n "${elector}" ]]; then
    hand_over || say "this instance ends without telling the others"
  fi
  stop "${elector}"
  stop "${server}"
  exit 0
}
trap leave TERM INT

is_whole() {
  local host theirs is_asked=""
  for host in "${HOSTS[@]}"; do
    [[ "${host}" != "${SELF}" ]] || continue
    theirs="$(progress_at "${host}")" || continue
    [[ -n "${theirs}" ]] || continue
    covers "$(own_progress)" "${theirs}" || return 1
    is_asked=yes
  done
  [[ -n "${is_asked}" ]]
}

fill() {
  say "copies the directory ${GENERATION} from the other instances"
  start_server ldapi:///
  until is_whole; do
    if ! kill -0 "${server}" 2>/dev/null; then
      say "the server ended before it had the whole directory"
      exit 1
    fi
    sleep 1
  done
  stop "${server}"
  touch "${OWN}/complete"
  sync "${OWN}/complete" "${OWN}"
  say "holds the whole directory ${GENERATION}"
}

rm -rf "${RUN_FOLDER:?}"/*
exec 9>"${DATA_FOLDER}/lock"
flock 9

if [[ -z "${GENERATION}" ]]; then
  say "waits for the first directory"
  sleep infinity &
  wait
fi
if ! is_generation "${GENERATION}"; then
  say "no name of a directory: ${GENERATION}"
  exit 1
fi

if [[ ! -e "${OWN}/complete" ]]; then
  rm -rf "${OWN:?}"
  mkdir "${OWN}"
fi
write_settings "${GENERATION}" "${settings}"
ulimit -n "${OPEN_FILES:?}"
[[ -e "${OWN}/complete" ]] || fill
forget_others

start_server "ldapi:/// ${LISTEN}"
ELECTOR_HOST_ID="${SELF}" \
  ELECTOR_PEERS="$(IFS=,; echo "${HOSTS[*]}")" \
  ELECTOR_PEER_TEMPLATE="{host}:${INSTANCE_PORT}" \
  ELECTOR_LDAP_SUFFIX="${SUFFIX}" \
  ELECTOR_LDAP_BIND_DN="cn=${GENERATION},cn=replication" \
  ELECTOR_LDAP_BIND_PASSWORD_FILE="${SECRETS}/replica_password" \
  python3 -m infinito_elector &
elector=$!
touch "${RUN_FOLDER}/open"

wait -n "${server}" "${elector}" || say "the server or the program that picks the writer ended with $?"
rm "${RUN_FOLDER}/open"
stop "${server}"
stop "${elector}"
exit 1
