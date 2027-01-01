#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-openldap/tests/integration/python/files/kubernetes/test_real_servers.py
# Arguments:
#   $1  what is saved, which is the one directory
# Output: every entry with its password and its groups as LDIF, and a last line
#         that says that this is the end
set -euo pipefail

slapcat -n 1 -F "${RUN_FOLDER:?}/slapd.d"
echo "# end of the $1"
