#!/usr/bin/env bash
set -euo pipefail

: "${WAZUH_TEST_API_CA:?}"
: "${WAZUH_TEST_API_PORT:?}"
: "${WAZUH_TEST_API_USERNAME:?}"
: "${WAZUH_TEST_CONTAINER:?}"
: "${WAZUH_TEST_HOSTS?}"
: "${WAZUH_TEST_PYTHON:?}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

IFS=, read -r -a hosts <<<"${WAZUH_TEST_HOSTS}"
if [ "${#hosts[@]}" -eq 0 ]; then
	echo "SKIP: no host of this deploy has to have a Wazuh agent"
	exit 0
fi

active_agent_of() {
	WAZUH_AGENT_ACTION=active \
		WAZUH_AGENT_NAME="$1" \
		WAZUH_API_CA="${WAZUH_TEST_API_CA}" \
		WAZUH_API_PORT="${WAZUH_TEST_API_PORT}" \
		API_USERNAME="${WAZUH_TEST_API_USERNAME}" \
		container exec -i \
		-e WAZUH_AGENT_ACTION \
		-e WAZUH_AGENT_NAME \
		-e WAZUH_API_CA \
		-e WAZUH_API_PORT \
		-e API_USERNAME \
		"${WAZUH_TEST_CONTAINER}" "${WAZUH_TEST_PYTHON}" - <"${here}/agents.py"
}

unwatched=0
for host in "${hosts[@]}"; do
	if answer="$(active_agent_of "${host}" 2>&1)"; then
		echo "OK: ${host} has exactly one active agent: ${answer}"
	else
		echo "FAIL: ${host} does not have exactly one active agent: ${answer}"
		unwatched=$((unwatched + 1))
	fi
done
if [ "${unwatched}" -ne 0 ]; then
	echo "FAIL: ${unwatched} of ${#hosts[@]} hosts are not watched"
	exit 1
fi
