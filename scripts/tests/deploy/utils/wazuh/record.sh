#!/usr/bin/env bash
# Records what the applications of a finished deploy log, for the job that lets
# one Wazuh read the lines of the whole run, and asks a deployed Wazuh what it
# found of them.
#
# Param:
#   $1               the checkout inside the hosts
#   $2...            the containers that are the hosts of the deploy
#   WAZUH_APPS       the applications under test
#   INFINITO_DISTRO  distro of the hosts
#   PYTHON           the interpreter, python3 when unset
set -euo pipefail

source_dir="${1:?Usage: record.sh <source> <host>...}"
shift
: "${WAZUH_APPS:?}" "${INFINITO_DISTRO:?}"

cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.."

echo ">>> Recording what ${WAZUH_APPS} logs of a request, a wrong password and a shell"
"${PYTHON:-python3}" -m utils.tests.wazuh.record \
	--apps "${WAZUH_APPS}" \
	--source "${source_dir}" \
	--out "/tmp/wazuh-lines/${INFINITO_DISTRO}/${WAZUH_APPS%% *}/lines.json" \
	"$@"
