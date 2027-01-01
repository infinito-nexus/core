#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_central_restore.py
# Arguments:
#   $1    the checksum of the SQL
#   $2    the database of a central engine that is replaced
#   $3    the name of the new database until swap/central/postgres.sh runs
#   $4    the name of the old one until it is gone
#   $5    the statement that tells whether the owner is an administrator, and
#         the owner
#   $6    the statements that make the new one
#   $7    the statements that add an extension
#   $8    the statement that removes the new one when it is not complete
#   $9... the extensions
# Input:
#   the SQL, which runs as the owner and reaches no other database
set -euo pipefail

checksum="$1" database="$2" fresh="$3" replaced="$4" own="$5" prepare="$6" extend="$7" drop="$8"
owner=""
shift 8

ask() {
    psql --no-psqlrc --quiet --tuples-only --no-align \
        --set ON_ERROR_STOP=1 --set VERBOSITY=terse \
        --set "database=${database}" --set "owner=${owner}" --set "fresh=${fresh}" --set "replaced=${replaced}" "$@"
}

clean_up() {
    ask --dbname postgres <<<"${drop}" >&2
}

said="$(ask --dbname postgres <<<"${own}")"
if [[ "${said%% *}" != f ]]; then
    echo "an administrator owns the database ${database}, and SQL of a backup never runs with such a login" >&2
    exit 1
fi
owner="${said#* }"
trap clean_up EXIT
ask --dbname postgres <<<"${prepare}" >/dev/null
for extension in "$@"; do
    ask --dbname "${fresh}" --set "extension=${extension}" <<<"${extend}"
done

sum="$({ { tee /dev/fd/3 | sha256sum >&4; } 3>&1 | ask --username "${owner}" --dbname "${fresh}" >/dev/null; } 4>&1 || exit 1)"
if [[ "${sum%% *}" != "${checksum}" ]]; then
    echo "the SQL did not arrive complete" >&2
    exit 1
fi
trap - EXIT
