#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-redis/tests/integration/python/files/kubernetes/test_real_servers.py
# Param: SCRIPTS - folder of these scripts
set -eu

# shellcheck source=roles/svc-db-redis/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

look "${OWN_ADDRESS:?}" | awk '
  $6 != 0 { exit 1 }
  $1 == "master" { exit 0 }
  { exit ($4 == "up" && $5 == 0 && $9 > 0) ? 0 : 1 }
  END { if (!NR) exit 1 }'
