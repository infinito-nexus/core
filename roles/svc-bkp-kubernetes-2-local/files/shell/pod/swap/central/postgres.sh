#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_central_restore.py
# Arguments:
#   $1  the database of a central engine that is replaced
#   $2  the name of the new one, which replay/central/postgres.sh filled
#   $3  the name of the old one until it is gone
#   $4  the statements that put the new one into the place of the old one
set -euo pipefail

psql --no-psqlrc --quiet --tuples-only --no-align --dbname postgres \
    --set ON_ERROR_STOP=1 --set VERBOSITY=terse \
    --set "database=$1" --set "fresh=$2" --set "replaced=$3" <<<"$4" >/dev/null
