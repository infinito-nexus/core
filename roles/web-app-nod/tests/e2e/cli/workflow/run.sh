#!/usr/bin/env bash
# Env (rendered into test.env from templates/test.env.j2):
#   GATEWAY_ENABLED  whether Nod uses the model gateway in this round
#   N8N_CONNECTED    whether the deploy connected n8n to Nod in this round
#   N8N_CONTAINER    n8n, set with the next three only when it is connected
#   N8N_EMAIL        n8n account the deploy connected to Nod
#   N8N_PASSWORD     password of that account
#   N8N_URL          API of n8n inside its own container
#   NOD_CONTAINER    addressable Nod server
set -euo pipefail

: "${GATEWAY_ENABLED:?}"
: "${N8N_CONNECTED:?}"
if [[ "${GATEWAY_ENABLED}" != "true" || "${N8N_CONNECTED}" != "true" ]]; then
	echo "[SKIP] Nod has no model or no n8n in this round, so it builds no workflow"
	exit 0
fi

: "${N8N_CONTAINER:?}"
: "${N8N_EMAIL:?}"
: "${N8N_PASSWORD:?}"
: "${N8N_URL:?}"
: "${NOD_CONTAINER:?}"

PREFIX="infinito-e2e-nod-"
run="$(od -An -N4 -tx4 /dev/urandom | tr -d ' ')"
stage="/tmp/${PREFIX}${run}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
removed=false

in_nod() {
	# nocheck: container-exec-resolver  address resolved by the caller and passed in
	container exec -i "${NOD_CONTAINER}" "$@"
}

ask_n8n() {
	# nocheck: container-exec-resolver  address resolved by the caller and passed in
	container exec -i -e N8N_EMAIL -e N8N_PASSWORD -e N8N_URL "${N8N_CONTAINER}" \
		node - "$1" "${PREFIX}" "${run}" <"${here}/n8n.js"
}

clean_up() {
	local status=$?
	trap - EXIT
	in_nod rm -rf "${stage}" </dev/null || status=1
	[[ "${removed}" == "true" ]] || ask_n8n remove || status=1
	exit "${status}"
}

trap clean_up EXIT
in_nod mkdir "${stage}" </dev/null
for file in draft.ts flow.js model.js; do
	in_nod tee "${stage}/${file}" <"${here}/${file}" >/dev/null
done
in_nod node "${stage}/flow.js" "${PREFIX}" "${run}" </dev/null
echo "[OK]   Nod built the workflow ${PREFIX}${run} in n8n and ran it"
ask_n8n check
removed=true
echo "[OK]   n8n holds it as a draft with the expected nodes and one successful run, and it is removed again"
