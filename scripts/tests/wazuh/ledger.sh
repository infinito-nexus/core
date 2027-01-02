#!/usr/bin/env bash
# Loads what earlier runs of this repository's base branch proved of the Wazuh monitoring.
#
# Param:
#   GH_TOKEN               reads the runs of the repository
#   GITHUB_REPOSITORY      owner/name
#   GITHUB_REPOSITORY_ID   its number
#   WAZUH_PROOF_ARTIFACT   name of the artifact
#   WAZUH_BASE_BRANCH      the branch whose runs count
#   WAZUH_LEDGER           where the ledger goes, left out when there is none
set -euo pipefail

: "${GH_TOKEN:?}" "${GITHUB_REPOSITORY:?}" "${GITHUB_REPOSITORY_ID:?}"
: "${WAZUH_PROOF_ARTIFACT:?}" "${WAZUH_BASE_BRANCH:?}" "${WAZUH_LEDGER:?}"

found="$(gh api --paginate "repos/${GITHUB_REPOSITORY}/actions/artifacts?name=${WAZUH_PROOF_ARTIFACT}&per_page=100" |
	jq --raw-output --slurp \
		--arg branch "${WAZUH_BASE_BRANCH}" \
		--argjson repository "${GITHUB_REPOSITORY_ID}" \
		'[.[].artifacts[]
			| select(.expired | not)
			| select(.workflow_run.head_branch == $branch)
			| select(.workflow_run.head_repository_id == $repository)]
			| sort_by(.created_at) | last | .workflow_run.id // empty')"

if [[ -z "${found}" ]]; then
	echo "No run on ${WAZUH_BASE_BRANCH} left a ${WAZUH_PROOF_ARTIFACT} artifact yet: nothing is proven so far."
	exit 0
fi

folder="$(mktemp -d)"
gh run download "${found}" --repo "${GITHUB_REPOSITORY}" --name "${WAZUH_PROOF_ARTIFACT}" --dir "${folder}"
mkdir -p "$(dirname "${WAZUH_LEDGER}")"
mv "${folder}/ledger.json" "${WAZUH_LEDGER}"
echo "Run ${found} proved what the monitoring is compared with."
