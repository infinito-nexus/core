#!/usr/bin/env bash
# Env (rendered into test.env from templates/test.env.j2):
#   DISCOURSE_TEST_CONTAINER      name of the Discourse container
#   DISCOURSE_TEST_DOMAIN         domain the forum is served under
#   DISCOURSE_TEST_IS_STACK_HOST  whether this host runs the container

set -euo pipefail

: "${DISCOURSE_TEST_CONTAINER:?}"
: "${DISCOURSE_TEST_DOMAIN:?}"
: "${DISCOURSE_TEST_IS_STACK_HOST:?}"

if [[ "${DISCOURSE_TEST_IS_STACK_HOST}" != "true" ]]; then
	echo "SKIP: not the stack host; web-app-discourse only runs there"
	exit 0
fi

marker="cli-container-log-$(date +%s)-$$"
planted="planted-${marker}"
since="$(date +%s)"

logged() {
	container logs --since "${since}" "${DISCOURSE_TEST_CONTAINER}" 2>&1
}

logged_within_deadline() {
	local _attempt
	for _attempt in {1..30}; do
		if logged | grep -E "$1" >/dev/null; then
			return 0
		fi
		sleep 1
	done
	echo "FAIL: the container log holds no line matching: $1" >&2
	return 1
}

status="$(container exec "${DISCOURSE_TEST_CONTAINER}" curl -sS -o /dev/null -w '%{http_code}' --max-time 60 \
	-A "${marker}\"" \
	-H "Host: ${DISCOURSE_TEST_DOMAIN}" \
	-H "Referer: https://${DISCOURSE_TEST_DOMAIN}/login?x=${planted}" \
	-H "Content-Type: application/json" \
	--data "{\"password\":\"${planted}" \
	"http://127.0.0.1/session?token=${planted}")"

if [[ "${status}" != "400" ]]; then
	echo "FAIL: the sign-in with broken JSON answered HTTP ${status}, not 400" >&2
	exit 1
fi

logged_within_deadline "\"POST /session HTTP/1\\.1\" 400 .*\"${marker}\\\\x22\""
logged_within_deadline "FATAL -- web-exception: .*Error occurred while parsing request parameters"

access_lines="$(logged | grep -cF "\"${marker}")"
if [[ "${access_lines}" != "1" ]]; then
	echo "FAIL: the container log holds ${access_lines} lines of one request, not 1" >&2
	exit 1
fi

if logged | grep -F "${planted}" >/dev/null; then
	echo "FAIL: the container log holds the query string, the Referer query or the password of the test request" >&2
	exit 1
fi

echo "ALL CHECKS PASSED"
