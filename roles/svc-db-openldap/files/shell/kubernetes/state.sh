#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-openldap/tests/integration/python/files/kubernetes/test_real_servers.py
# Output: the name of each directory this instance holds complete, and "end"
set -euo pipefail

# shellcheck source=roles/svc-db-openldap/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

for mark in "${DATA_FOLDER}"/*/complete; do
  name="${mark%/complete}"
  name="${name##*/}"
  if [[ -e "${mark}" ]] && is_generation "${name}"; then
    echo "${name}"
  fi
done
echo end
