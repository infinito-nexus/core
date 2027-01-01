#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_central_backup.py
# Arguments:
#   $1  a database of a central engine
#   $2  a query
# Output:
#   its answer
set -euo pipefail

export PGOPTIONS='-c search_path=pg_catalog'
exec psql --no-psqlrc --quiet --tuples-only --no-align --set ON_ERROR_STOP=1 \
    --dbname "$1" --command "$2"
