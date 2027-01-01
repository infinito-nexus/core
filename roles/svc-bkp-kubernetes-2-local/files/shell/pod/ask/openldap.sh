#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/openldap/test_replay.py
# Output: the directories this instance of the central OpenLDAP holds, and "end"
set -euo pipefail

exec /bin/bash "${SCRIPTS:?}/state.sh"
