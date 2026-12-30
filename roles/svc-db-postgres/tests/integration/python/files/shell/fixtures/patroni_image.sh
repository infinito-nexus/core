#!/bin/sh
# Param: STUB_ROOT/store - what the coordination store says, one line per question; "down" does not answer, the last line stays
# Param: STUB_ROOT/running - service name of every instance whose database answers, one per line
# Param: STUB_ROOT/calls - log of the steps in their order
set -eu
calls="${STUB_ROOT}/calls"
store="${STUB_ROOT}/store"
case "$(basename "$0")" in
gosu)
  shift
  exec "$@"
  ;;
hostname) echo 10.0.0.5 ;;
patronictl)
  answer="$(head -n 1 "${store}")"
  if [ "$(wc -l <"${store}")" -gt 1 ]; then
    tail -n +2 "${store}" >"${store}.next"
    mv "${store}.next" "${store}"
  fi
  echo "store ${answer}" >>"${calls}"
  [ "${answer}" != down ]
  echo "+ Cluster: postgres (${answer}) +"
  ;;
pg_isready)
  while [ "$1" != -h ]; do shift; done
  grep -qxF "$2" "${STUB_ROOT}/running" || exit 2
  ;;
patroni) echo start >>"${calls}" ;;
sleep) echo "sleep $1" >>"${calls}" ;;
chown | install) ;;
*) exit 64 ;;
esac
