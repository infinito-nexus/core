#!/usr/bin/env bash
set -euo pipefail

: "${MCP_DEPLOYMENT_MODE:?}"
: "${MCP_TEST_IMAGE:?}"
: "${MCP_TEST_NETWORK:?}"
: "${WORDPRESS_TEST_ACCOUNT:?}"
: "${WORDPRESS_TEST_HOST:?}"
: "${WORDPRESS_TEST_IS_STACK_HOST:?}"
: "${WORDPRESS_TEST_LOG:?}"
: "${WORDPRESS_TEST_LOG_SECONDS:?}"
: "${WORDPRESS_TEST_URL:?}"

SINCE=10m
SLEEP_SECONDS=5

if [[ "${WORDPRESS_TEST_IS_STACK_HOST}" != "true" ]]; then
	echo "SKIP: not a stack host, so the log of ${WORDPRESS_TEST_LOG} cannot be read here"
	exit 0
fi

probe="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/signin_log.py"
run="$(cat /proc/sys/kernel/random/uuid)"

log=(container logs --since "${SINCE}" "${WORDPRESS_TEST_LOG}")
if [[ "${MCP_DEPLOYMENT_MODE}" == "swarm" ]]; then
	log=(container service logs --raw --since "${SINCE}" "${WORDPRESS_TEST_LOG}")
fi

container run --rm -i --network "${MCP_TEST_NETWORK}" "${MCP_TEST_IMAGE}" \
	python3 - send "${WORDPRESS_TEST_URL}" "${WORDPRESS_TEST_HOST}" "${WORDPRESS_TEST_ACCOUNT}" "${run}" <"${probe}"

deadline=$((SECONDS + WORDPRESS_TEST_LOG_SECONDS))
while ! report="$("${log[@]}" 2>&1 | python3 -I "${probe}" check "${WORDPRESS_TEST_ACCOUNT}" "${run}")"; do
	if [[ "${report}" == *LEAKED* || ${SECONDS} -ge ${deadline} ]]; then
		echo "${report}" >&2
		exit 1
	fi
	sleep "${SLEEP_SECONDS}"
done
echo "${report}"
