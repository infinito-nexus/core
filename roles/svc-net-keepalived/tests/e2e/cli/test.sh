#!/usr/bin/env bash
set -euo pipefail

: "${SHARED_ADDRESS:?}" "${SHARED_HEALTH_NAME:?}" "${SHARED_PROXY_CONTAINER:?}"

holds() {
	[[ -n "$(ip -brief address show to "${SHARED_ADDRESS}")" ]]
}

await() {
	local wanted="$1" limit="$2" started="${SECONDS}"
	while ((SECONDS - started < limit)); do
		if { [[ "${wanted}" == held ]] && holds; } || { [[ "${wanted}" == released ]] && ! holds; }; then
			echo "[OK]   ${SHARED_ADDRESS} ${wanted} after $((SECONDS - started)) s"
			return
		fi
		sleep 0.2
	done
	echo "[FAIL] ${SHARED_ADDRESS} not ${wanted} after ${limit} s" >&2
	return 1
}

resume() {
	container start "${SHARED_PROXY_CONTAINER}" >/dev/null
}

await held 15
curl --silent --fail --max-time 5 --output /dev/null \
	--header "Host: ${SHARED_HEALTH_NAME}" "http://${SHARED_ADDRESS}/"
echo "[OK]   the proxy answers on ${SHARED_ADDRESS}"

trap resume EXIT
container stop "${SHARED_PROXY_CONTAINER}" >/dev/null
await released 15
trap - EXIT
resume
await held 60
