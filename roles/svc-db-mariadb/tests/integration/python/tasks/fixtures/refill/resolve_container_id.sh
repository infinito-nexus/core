#!/bin/sh
# Param: STUB_INSTANCES - directory of all instances, one per host id
# Param: $2 - service key, mariadb-<host id>
test -d "${STUB_INSTANCES}/${2#mariadb-}" || exit 67
printf '%s\n' "$2"
