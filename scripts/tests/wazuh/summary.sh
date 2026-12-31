#!/usr/bin/env bash
# Shows the proven tiers on the page of the run.
#
# Param:
#   WAZUH_OUT_DIR         holds proven-tiers.md once the lines were read
#   GITHUB_STEP_SUMMARY   the page of the run
set -euo pipefail

: "${WAZUH_OUT_DIR:?}" "${GITHUB_STEP_SUMMARY:?}"

tiers="${WAZUH_OUT_DIR}/proven-tiers.md"
if [[ -f "${tiers}" ]]; then
	cat "${tiers}" >>"${GITHUB_STEP_SUMMARY}"
else
	echo "Wazuh monitoring: not proven, the recorded lines were not read." >>"${GITHUB_STEP_SUMMARY}"
fi
