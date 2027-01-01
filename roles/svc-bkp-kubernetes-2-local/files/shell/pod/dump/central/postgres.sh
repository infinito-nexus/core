#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_central_backup.py
# Arguments:
#   $1  a database of a central engine
# Output: the database as SQL that its owner may run, so without its extensions
set -euo pipefail

exec pg_dump --no-owner --exclude-extension '*' --dbname "$1"
