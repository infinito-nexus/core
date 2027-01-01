#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the name of the new database, which replay/postgres.sh filled
#   $2  the name of the old one until it is gone
#   $3  the statements that put the new one into the place of the old one
set -euo pipefail

psql --username "${POSTGRES_USER}" --no-psqlrc --quiet --tuples-only --no-align --dbname template1 \
    --set ON_ERROR_STOP=1 --set VERBOSITY=terse \
    --set "database=${POSTGRES_DB}" --set "fresh=$1" --set "replaced=$2" <<<"$3" >/dev/null
