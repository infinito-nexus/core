#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the checksum of the SQL
# Input: the SQL that replaces the database of the pod
set -euo pipefail

export MYSQL_PWD="${MYSQL_ROOT_PASSWORD}"
sum="$({ { tee /dev/fd/3 | sha256sum >&4; } 3>&1 | mariadb --user=root >/dev/null; } 4>&1)"
if [[ "${sum%% *}" != "$1" ]]; then
    echo "the SQL did not arrive complete" >&2
    exit 1
fi
