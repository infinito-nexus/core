#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_script.py
# Output: the database of the pod as SQL that replaces it
set -euo pipefail

export MYSQL_PWD="${MYSQL_ROOT_PASSWORD}"
exec mariadb-dump --user=root --single-transaction --routines --triggers --events \
    --add-drop-database --databases "${MYSQL_DATABASE}"
