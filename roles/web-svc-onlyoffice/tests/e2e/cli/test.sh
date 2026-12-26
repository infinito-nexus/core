#!/usr/bin/env bash
# Args:
#   CLI_DEADLINE: environment; epoch second at which the harness ends this script.
#   LOG_TEST_CONTAINER: environment; container whose output is read.
#   LOG_TEST_MODE: environment; compose or swarm.
#   LOG_TEST_ORIGIN: environment; published address the front proxy sends its requests to.
set -euo pipefail

: "${CLI_DEADLINE:?}"
: "${LOG_TEST_CONTAINER:?}"
: "${LOG_TEST_MODE:?}"
: "${LOG_TEST_ORIGIN:?}"

REQUEST_SECONDS=20
SLEEP_SECONDS=5
LAST_START=$((CLI_DEADLINE - 3 * REQUEST_SECONDS))

if [ "${LOG_TEST_MODE}" = "swarm" ]; then
    echo "SKIP: a swarm stack publishes no port this check could send its requests to"
    exit 0
fi

request() {
    curl -sS -o /dev/null --noproxy '*' --max-time "${REQUEST_SECONDS}" "$@"
}

until request -f "${LOG_TEST_ORIGIN}/healthcheck"; do
    if [ "$(date +%s)" -ge "${LAST_START}" ]; then
        echo "FAIL: the document service does not answer" >&2
        exit 1
    fi
    sleep "${SLEEP_SECONDS}"
done

run="$(cat /proc/sys/kernel/random/uuid)"
path="/log-check-${run}"
planted="planted-${run}"
since="$(date +%s)"

send() {
    request -H "Cookie: planted=${planted}" -H "Authorization: Bearer ${planted}.${planted}.${planted}" \
        -H "Referer: https://ref.example/from?key=${planted}" "$@"
}

count() {
    grep -c "$@" <<<"${log}" || [ "$?" -eq 1 ]
}

send "${LOG_TEST_ORIGIN}${path}?token=${planted}"
send -H "Content-Type: application/json" -d '{"c":"version"}' "${LOG_TEST_ORIGIN}/command"

while true; do
    sleep "${SLEEP_SECONDS}"
    log="$(container logs --since "${since}" "${LOG_TEST_CONTAINER}" 2>&1)"
    requests="$(count -F "\"uri\":\"${path}\"")"
    complete="$(count -E "^\{\"timestamp\":\"[^\"]+\",\"client_ip\":\"[0-9a-f.:]+\",\"method\":\"GET\",\"uri\":\"${path}\",\"status\":[0-9]{3},\"bytes_sent\":[0-9]+,")"
    rejected="$(count -F "checkJwt error")"
    secrets="$(count -F "${planted}")"
    if [ "${complete}" -ge 1 ] && [ "${rejected}" -ge 1 ]; then
        break
    fi
    if [ "$(date +%s)" -ge "${LAST_START}" ]; then
        break
    fi
done

result="${requests} access lines, ${complete} of them complete, ${rejected} rejected tokens, ${secrets} lines with a planted secret"
if [ "${requests}" -ne 1 ] || [ "${complete}" -ne 1 ] || [ "${rejected}" -lt 1 ] || [ "${secrets}" -ne 0 ]; then
    echo "FAIL: the container output holds ${result}; expected 1, 1, at least 1 and 0" >&2
    exit 1
fi
echo "OK: the container output holds ${result}"
