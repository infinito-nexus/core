#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/openldap/test_replay.py
# Arguments:
#   $1  the checksum of the entries
#   $2  the name of the new directory, which nobody opens before the cluster
#       names it
# Input: the entries as LDIF
set -euo pipefail

exec /bin/bash "${SCRIPTS:?}/load.sh" "$2" "$1"
