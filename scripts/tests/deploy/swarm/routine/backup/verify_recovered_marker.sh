#!/usr/bin/env bash
# Arguments:
#   APP_ID  environment: app whose sentinel /tmp/dr-drill-verify-<APP_ID>.env
#           base.sh wrote after the drill
# Output:
#   SKIP and exit 0 without a sentinel; exit 1 when the DR marker is missing on
#   the live NFS volume or a stack in DR_REMOVED_STACKS did not converge
set -euo pipefail

DR_VERIFY_ENV="/tmp/dr-drill-verify-${APP_ID:?APP_ID required (matrix sets it)}.env"
if [ ! -f "${DR_VERIFY_ENV}" ]; then
	echo "SKIP DR verify: the drill recovered nothing for ${APP_ID}"
	exit 0
fi
# shellcheck disable=SC1090
. "${DR_VERIFY_ENV}"

if ! docker exec "${NFS_SERVER}" grep -qF "${DR_TOKEN}" "${NFS_VOL_DIR}/${DR_MARKER}" 2>/dev/null; then
	echo "FAILURE: DR-drill marker missing on the live volume after recover + update pass"
	exit 1
fi
for _stack in ${DR_REMOVED_STACKS:-}; do
	docker exec "${MGR}" bash "${BKP_IN_NODE}/04_stack/converged.sh" "${_stack}"
done
echo "==> DR drill PASSED: backup -> teardown -> recover -> live marker verified on the NFS export and the removed consumer stacks converged after the update pass"
