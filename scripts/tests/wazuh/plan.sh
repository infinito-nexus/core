#!/usr/bin/env bash
# Names the deploys of this night: the fixed ones with the full stack and the
# applications whose last try is the longest ago.
#
# Param:
#   WAZUH_LEDGER    what earlier runs proved, may be missing
#   GITHUB_OUTPUT   gets rows, the matrix of the deploys, and planned
set -euo pipefail

: "${WAZUH_LEDGER:?}" "${GITHUB_OUTPUT:?}"

cd "$(dirname "${BASH_SOURCE[0]}")/../../.."
python3 -m utils.tests.wazuh.plan --ledger "${WAZUH_LEDGER}" >>"${GITHUB_OUTPUT}"
