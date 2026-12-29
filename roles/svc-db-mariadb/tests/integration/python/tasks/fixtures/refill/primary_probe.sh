#!/bin/sh
# Param: STUB_INSTANCES - directory of all instances, one per host id
# Param: $2 - service key, mariadb-<host id>
exec grep -q '"read_only": 0' "${STUB_INSTANCES}/${2#mariadb-}/server.json"
