#!/usr/bin/env bash
# Args:
#   LOG_TEST_CONTAINER: environment; container whose output is read.
#   LOG_TEST_DOMAIN: environment; domain pretix answers to.
#   LOG_TEST_MODE: environment; compose or swarm.
#   LOG_TEST_ORIGIN: environment; published address the front proxy sends its requests to.
#   LOG_TEST_SITE: environment; scheme and host the sign-in form reports as its origin.
set -euo pipefail

: "${LOG_TEST_CONTAINER:?}"
: "${LOG_TEST_DOMAIN:?}"
: "${LOG_TEST_MODE:?}"
: "${LOG_TEST_ORIGIN:?}"
: "${LOG_TEST_SITE:?}"

ATTEMPTS=15
SLEEP_SECONDS=2
CLIENT="203.0.113.9"

if [ "${LOG_TEST_MODE}" = "swarm" ]; then
    echo "SKIP: a swarm stack publishes no port this check could send its requests to"
    exit 0
fi

run="$(cat /proc/sys/kernel/random/uuid)"
agent="log-check-${run}"
planted="planted${run//-/}"
referer="https://ref.example/org/event/order/C0DE/${planted}/open/${planted}/?key=${planted}"
pad="$(printf 'x/%.0s' {1..350})"
long_method="LOGCHECKLOGCHECKLOG"
long_agent="${agent}${pad}"
long_referer="https://ref.example/${pad}"
since="$(date +%s)"

send() {
    curl -sS --noproxy '*' --connect-timeout 5 --max-time 60 \
        -A "${agent}" -H "Host: ${LOG_TEST_DOMAIN}" -H "X-Real-IP: ${CLIENT}" \
        -H "Referer: ${referer}" "$@"
}

count() {
    grep -c "$@" <<<"${log}" || [ "$?" -eq 1 ]
}

page="$(send -i -H "Authorization: Bearer ${planted}" "${LOG_TEST_ORIGIN}/control/login?token=${planted}")"
cookies="$(sed -nE 's/^set-cookie: ([^;]+);.*/\1/Ip' <<<"${page}" | paste -sd ';')"
csrf="$(sed -nE 's/.*name="csrfmiddlewaretoken" value="([^"]+)".*/\1/p' <<<"${page}")"
send -o /dev/null -H "Cookie: ${cookies};planted=${planted}" \
    --data-urlencode "csrfmiddlewaretoken=${csrf}" --data-urlencode "origin=${LOG_TEST_SITE}" \
    -d "email=${agent}@example.org" -d "password=${planted}" \
    "${LOG_TEST_ORIGIN}/control/login"
send -o /dev/null "${LOG_TEST_ORIGIN}/control/invite/${planted}"
send -o /dev/null "${LOG_TEST_ORIGIN}/static/${run}?key=${planted}"
send -o /dev/null -X POST -H "Content-Length: 1000000000000" "${LOG_TEST_ORIGIN}/control/login?token=${planted}"
agent="${long_agent}" referer="${long_referer}" send -o /dev/null -X "${long_method}" "${LOG_TEST_ORIGIN}/${pad}"

head="^${CLIENT//./\\.} - - \[[^]]+\]"
line="${head} \"(GET|POST) /control/(login|invite/\[redacted\]) HTTP/1\.1\" [0-9]{3} [0-9]+ \"https://ref\.example/org/event/order/C0DE/\[redacted\]\" \"${agent}\"$"
path="/${pad}"
cut_line="${head} \"${long_method:0:16} ${path:0:640} HTTP/1\.1\" [0-9]{3} [0-9]+ \"${long_referer:0:256}\" \"${long_agent:0:256}\"$"
for _ in $(seq 1 "${ATTEMPTS}"); do
    log="$(container logs --since "${since}" "${LOG_TEST_CONTAINER}" 2>&1)"
    requests="$(count -F "\"${agent}\"")"
    complete="$(count -E "${line}")"
    shortened="$(count -E "${cut_line}")"
    failures="$(count -F "Backend login invalid.")"
    secrets="$(count -F "${planted}")"
    if [ "${complete}" -ge 4 ] && [ "${shortened}" -ge 1 ] && [ "${failures}" -ge 1 ]; then
        break
    fi
    sleep "${SLEEP_SECONDS}"
done

result="${requests} access lines, ${complete} of them complete, ${shortened} shortened, ${failures} failed sign-ins, ${secrets} lines with a planted secret"
if [ "${requests}" -ne 4 ] || [ "${complete}" -ne 4 ] || [ "${shortened}" -ne 1 ] || [ "${failures}" -ne 1 ] || [ "${secrets}" -ne 0 ]; then
    echo "FAIL: the container output holds ${result}; expected 4, 4, 1, 1 and 0" >&2
    exit 1
fi
echo "OK: the container output holds ${result}"
