#!/bin/sh
# Param: FAKE_VOLUMES - directory with one directory per host, which holds one directory per docker volume
# Param: FAKE_SERVICES - file with one swarm service and its replicas per line, or "error: " and what docker answers instead
# Param: $PPID - the asking script; Ansible starts it below a directory named after the host
set -eu
host="$(tr '\0' '\n' <"/proc/${PPID}/cmdline" | sed -n 's#.*/remote-\([^/]*\)/.*#\1#p' | head -n 1)"
case "$1 $2" in
"volume ls") ls "${FAKE_VOLUMES}/${host}" ;;
"volume inspect")
  for name in "$@"; do :; done
  printf '%s\n' "${FAKE_VOLUMES}/${host}/${name}"
  ;;
"service ls")
  if grep -q '^error: ' "${FAKE_SERVICES}"; then
    cat "${FAKE_SERVICES}" >&2
    exit 1
  fi
  case "$*" in
  *.Replicas*) cat "${FAKE_SERVICES}" ;;
  *) cut -d ' ' -f 1 "${FAKE_SERVICES}" ;;
  esac
  ;;
*) exit 64 ;;
esac
