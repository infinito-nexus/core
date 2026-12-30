#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the checksum of the SQL
# Input: the SQL that becomes the database of the pod
set -euo pipefail

fresh="${POSTGRES_DB}_restore"

ask() {
    psql --username "${POSTGRES_USER}" --no-psqlrc --quiet --set ON_ERROR_STOP=1 "$@"
}

ask --dbname template1 \
    --command "DROP DATABASE IF EXISTS \"${fresh}\"" \
    --command "CREATE DATABASE \"${fresh}\" TEMPLATE template0"

sum="$({ { tee /dev/fd/3 | sha256sum >&4; } 3>&1 | ask --dbname "${fresh}" >/dev/null; } 4>&1)"
if [[ "${sum%% *}" != "$1" ]]; then
    echo "the SQL did not arrive complete" >&2
    exit 1
fi

ask --dbname template1 \
    --command "DROP DATABASE IF EXISTS \"${POSTGRES_DB}\" WITH (FORCE)" \
    --command "ALTER DATABASE \"${fresh}\" RENAME TO \"${POSTGRES_DB}\""
