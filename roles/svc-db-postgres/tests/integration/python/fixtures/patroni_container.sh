#!/bin/sh
# Param: STUB_ROOT/positions - directory with the answer of every instance that says how far its data goes
# Param: STUB_ROOT/services - names of the services the swarm runs, one per line
# Param: STUB_ROOT/keys - keys in the coordination store, one per line; without the file no member of it answers
# Param: STUB_ROOT/shut_out - instances that cannot log in to the coordination store, one per line
# Param: STUB_ROOT/calls - log of every restart; the instance that restarted first leads
set -eu
calls="${STUB_ROOT}/calls"
case "$*" in
"service ls "*) exec cat "${STUB_ROOT}/services" ;;
"service update "*)
  for service in "$@"; do :; done
  echo "restart ${service#postgres_}" >>"${calls}"
  ;;
*" etcdctl "*" get --prefix /service/postgres/ "*) exec cat "${STUB_ROOT}/keys" ;;
*" psql "*)
  for word in "$@"; do
    case "${word}" in "postgres postgres-"*) exec cat "${STUB_ROOT}/positions/${word#postgres }" ;; esac
  done
  exit 64
  ;;
*" patronictl "*)
  for word in "$@"; do
    case "${word}" in "postgres postgres-"*) if grep -qx "${word#postgres }" "${STUB_ROOT}/shut_out"; then exit 1; fi ;; esac
  done
  role=Leader
  separator=
  printf '['
  while read -r _ member; do
    printf '%s{"Member": "%s", "Role": "%s"}' "${separator}" "${member}" "${role}"
    role=Replica
    separator=", "
  done <"${calls}"
  printf ']\n'
  ;;
*) exit 64 ;;
esac
