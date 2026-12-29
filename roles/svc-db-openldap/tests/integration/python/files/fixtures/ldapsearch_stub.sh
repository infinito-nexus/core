#!/bin/sh
# Param: STUB_ROOT/peers - directory with one file per instance: "directory", "empty", or "late" that is empty from the second question on
set -eu
if [ "$(basename "$0")" = sleep ]; then exit 0; fi
while [ "$1" != -H ]; do shift; done
peer="${STUB_ROOT}/peers/${2#ldap://openldap-}"
state="$(cat "${peer}" 2>/dev/null || echo down)"
case "${state}" in
directory) exit 0 ;;
empty) exit 32 ;;
late)
  echo empty >"${peer}"
  exit 255
  ;;
*) exit 255 ;;
esac
