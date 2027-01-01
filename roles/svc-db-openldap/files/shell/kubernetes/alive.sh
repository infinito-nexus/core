#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-openldap/tests/integration/python/files/kubernetes/test_ready.py
# Returns: whether the server still answers and the program that picks the writer still goes round, once this instance has opened it
set -euo pipefail

# shellcheck source=roles/svc-db-openldap/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

if [[ -e "${RUN_FOLDER:?}/open" ]]; then
  answers ldapi:///
  python3 -m infinito_elector.pulse
fi
