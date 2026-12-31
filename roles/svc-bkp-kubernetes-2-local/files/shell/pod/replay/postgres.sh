#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the checksum of the SQL
#   $2  the name of the new database until swap/postgres.sh runs
#   $3  the name of the old one until it is gone
#   $4  the statements that make the new one
#   $5  the statement that removes the new one when it is not complete
# Input:
#   the SQL that becomes the database of the pod
set -euo pipefail

checksum="$1" fresh="$2" replaced="$3" prepare="$4" drop="$5"

ask() {
    psql --username "${POSTGRES_USER}" --no-psqlrc --quiet --tuples-only --no-align \
        --set ON_ERROR_STOP=1 --set VERBOSITY=terse \
        --set "owner=${POSTGRES_USER}" --set "fresh=${fresh}" --set "replaced=${replaced}" "$@"
}

clean_up() {
    ask --dbname template1 <<<"${drop}" >&2
}

trap clean_up EXIT
ask --dbname template1 <<<"${prepare}" >/dev/null

sum="$({ { tee /dev/fd/3 | sha256sum >&4; } 3>&1 | ask --dbname "${fresh}" >/dev/null; } 4>&1 || exit 1)"
if [[ "${sum%% *}" != "${checksum}" ]]; then
    echo "the SQL did not arrive complete" >&2
    exit 1
fi
trap - EXIT
