#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the checksum of the SQL
#   $2  the file that keeps the SQL until swap/mariadb.sh runs it. One of an
#       older restore has another end after the last underscore
# Input:
#   the SQL that replaces the database of the pod
set -euo pipefail

checksum="$1" file="$2"

clean_up() {
    rm -f -- "${file}"
}

umask 077
rm -f -- "${file%_*}"_*.sql
trap clean_up EXIT
sum="$(tee "${file}" | sha256sum)"
if [[ "${sum%% *}" != "${checksum}" ]]; then
    echo "the SQL did not arrive complete" >&2
    exit 1
fi
trap - EXIT
