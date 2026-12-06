#!/usr/bin/env bash
# Param: $1 path of migration.sh; prints "<rc>|<path>" of its migration_checkout
# shellcheck source=/dev/null
. "$1"
rc=0
out="$(migration_checkout)" || rc=$?
printf '%s|%s\n' "${rc}" "${out}"
