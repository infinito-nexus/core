#!/usr/bin/env bash
# Env:
#   STUB_ROOT  directory with the files engine, the answer of container info, networks, one "<name> <subnet>..." line per network, query, the one the database answers, and runners, its answer
set -euo pipefail

echo "$*" >>"${STUB_ROOT}/calls"
case "$1 $2" in
"info --format") cat "${STUB_ROOT}/engine" ;;
"network ls") cut -d ' ' -f 1 "${STUB_ROOT}/networks" ;;
"network inspect") cat "${STUB_ROOT}/networks" ;;
"exec -i")
  cmp - "${STUB_ROOT}/query"
  cat "${STUB_ROOT}/runners"
  ;;
*)
  echo "unexpected call: $*" >&2
  exit 2
  ;;
esac
