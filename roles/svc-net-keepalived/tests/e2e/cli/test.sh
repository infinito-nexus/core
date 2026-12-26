#!/usr/bin/env bash
set -euo pipefail

: "${SHARED_ADDRESS:?}" "${SHARED_HEALTH_NAME:?}" "${SHARED_PROXY_CONTAINER:?}"

holds() {
	[[ -n "$(ip -brief address show to "${SHARED_ADDRESS}")" ]]
}

await() {
	local wanted="$1" started="${SECONDS}"
	while ((SECONDS - started < 15)); do
		if { [[ "${wanted}" == held ]] && holds; } || { [[ "${wanted}" == released ]] && ! holds; }; then
			echo "[OK]   ${SHARED_ADDRESS} ${wanted} after $((SECONDS - started)) s"
			return
		fi
		sleep 0.2
	done
	echo "[FAIL] ${SHARED_ADDRESS} not ${wanted} after 15 s" >&2
	return 1
}

resume() {
	container unpause "${SHARED_PROXY_CONTAINER}" >/dev/null
}

await held
curl --silent --fail --max-time 5 --output /dev/null \
	--header "Host: ${SHARED_HEALTH_NAME}" "http://${SHARED_ADDRESS}/"
echo "[OK]   the proxy answers on ${SHARED_ADDRESS}"

container pause "${SHARED_PROXY_CONTAINER}" >/dev/null
trap resume EXIT
await released
trap - EXIT
resume
await held
