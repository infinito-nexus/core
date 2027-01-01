#!/bin/sh
# Param: STUB_ROOT/services - directory with one file per swarm service that holds its replicas
# Param: STUB_ROOT/slow - how many questions about tasks still find the stopped server running
# Param: STUB_ROOT/calls - log of every scale and of what each question about tasks was told
set -eu
services="${STUB_ROOT}/services"
calls="${STUB_ROOT}/calls"
case "$1 $2" in
"service ls")
  for file in "${services}"/*; do
    name="$(basename "${file}")"
    case "$*" in
    *.Replicas*) printf '%s %s/%s\n' "${name}" "$(cat "${file}")" "$(cat "${file}")" ;;
    *) printf '%s\n' "${name}" ;;
    esac
  done
  ;;
"service scale")
  shift 3
  for term in "$@"; do
    echo "scale ${term}" >>"${calls}"
    [ -e "${services}/${term%=*}" ]
    printf '%s' "${term#*=}" >"${services}/${term%=*}"
  done
  ;;
"service ps")
  asked="$(grep -c '^tasks ' "${calls}" || true)"
  if [ "${asked}" -lt "$(cat "${STUB_ROOT}/slow")" ]; then
    echo "tasks running" >>"${calls}"
    printf 'Running 2 seconds ago\nShutdown 3 days ago\n'
  else
    echo "tasks gone" >>"${calls}"
    printf 'Shutdown 3 days ago\n'
  fi
  ;;
*) exit 64 ;;
esac
