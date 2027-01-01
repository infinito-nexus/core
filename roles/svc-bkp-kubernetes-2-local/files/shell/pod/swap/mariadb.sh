#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the file with the SQL, which replay/mariadb.sh filled. It is gone as soon
#       as the replay has opened it
# Input:
#   nothing, but it stays open as long as the caller waits, and the replay ends with it
set -euo pipefail

export MYSQL_PWD="${MYSQL_ROOT_PASSWORD}"
exec 3<&0 <"$1"
rm -f -- "$1"
{ read -r _ <&3 || while kill "$$"; do sleep 1; done; } >/dev/null 2>&1 &
exec mariadb --user=root 3<&- >/dev/null
