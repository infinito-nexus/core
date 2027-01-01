#!/bin/bash
# Returns: whether this instance holds the whole directory and answers. One that
#          waits for the first directory has nothing to do, so it is ready.
set -euo pipefail

# shellcheck source=roles/svc-db-openldap/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

if [[ -n "${GENERATION}" ]]; then
  [[ -e "${RUN_FOLDER:?}/open" ]]
  answers "${LISTEN}"
fi
