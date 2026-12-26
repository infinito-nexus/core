#!/usr/bin/env bash
# Args:
#   LOG_TEST_CONTAINER: environment; container whose output is read.
#   LOG_TEST_DOMAIN: environment; domain Snipe-IT answers to.
#   LOG_TEST_MODE: environment; compose or swarm.
#   LOG_TEST_ORIGIN: environment; published address the front proxy sends its requests to.
set -euo pipefail

: "${LOG_TEST_CONTAINER:?}"
: "${LOG_TEST_DOMAIN:?}"
: "${LOG_TEST_MODE:?}"
: "${LOG_TEST_ORIGIN:?}"

ATTEMPTS=15
SLEEP_SECONDS=2
CLIENT="203.0.113.9"
ALLOWED_FAILURES=5

if [ "${LOG_TEST_MODE}" = "swarm" ]; then
    echo "SKIP: a swarm stack publishes no port this check could send its requests to"
    exit 0
fi

run="$(cat /proc/sys/kernel/random/uuid)"
agent="log-check-${run}"
planted="planted-${run}"
referer="https://ref.example/from?key=${planted}"
pad="$(printf 'x/%.0s' {1..350})"
locked="locked-${run}"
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

page="$(send -i -H "Authorization: Bearer ${planted}" "${LOG_TEST_ORIGIN}/login?token=${planted}")"
cookies="$(sed -nE 's/^set-cookie: ([^;]+);.*/\1/Ip' <<<"${page}" | paste -sd ';')"
csrf="$(sed -nE 's/.*name="_token" value="([^"]+)".*/\1/p' <<<"${page}")"
send -o /dev/null -H "Cookie: ${cookies};planted=${planted}" \
    --data-urlencode "_token=${csrf}" --data-urlencode "username=${agent}"$'\n'"forged-${run}" -d "password=${planted}" \
    "${LOG_TEST_ORIGIN}/login"
for host in $(seq 1 "$((ALLOWED_FAILURES + 3))"); do
    agent="${locked}" send -o /dev/null -H "Cookie: ${cookies}" -H "X-Forwarded-For: 192.0.2.${host}, ${CLIENT}" \
        --data-urlencode "_token=${csrf}" -d "username=${locked}" -d "password=${planted}" \
        "${LOG_TEST_ORIGIN}/login"
done
send -o /dev/null "${LOG_TEST_ORIGIN}/password/reset/${planted}"
agent="${long_agent}" referer="${long_referer}" send -o /dev/null -X "${long_method}" "${LOG_TEST_ORIGIN}/${pad}"

head="^${CLIENT//./\\.} - - \[[^]]+\]"
line="${head} \"(GET|POST) /(login|password/reset/\[redacted\]) HTTP/1\.1\" [0-9]{3} [0-9]+ \"https://ref\.example/from\" \"${agent}\"$"
path="/${pad}"
cut_line="${head} \"${long_method:0:16} ${path:0:640} HTTP/1\.1\" [0-9]{3} ([0-9]+|-) \"${long_referer:0:256}\" \"${long_agent:0:256}\"$"
refusal="{\"message\":\"Refused sign-in\",\"context\":{\"address\":\"${CLIENT}\",\"user\":\"${agent}?forged-${run}\"},\"level\":300,"
for _ in $(seq 1 "${ATTEMPTS}"); do
    log="$(container logs --since "${since}" "${LOG_TEST_CONTAINER}" 2>&1)"
    requests="$(count -F "\"${agent}\"")"
    complete="$(count -E "${line}")"
    shortened="$(count -E "${cut_line}")"
    failures="$(count -F "${refusal}")"
    tried="$(count -F "\"user\":\"${locked}\"")"
    secrets="$(count -F "${planted}")"
    if [ "${complete}" -ge 3 ] && [ "${shortened}" -ge 1 ] && [ "${failures}" -ge 1 ] && [ "${tried}" -ge "${ALLOWED_FAILURES}" ]; then
        break
    fi
    sleep "${SLEEP_SECONDS}"
done

result="${requests} access lines, ${complete} of them complete, ${shortened} shortened, ${failures} failed sign-ins, ${tried} tries before the lockout, ${secrets} lines with a planted secret"
if [ "${requests}" -ne 3 ] || [ "${complete}" -ne 3 ] || [ "${shortened}" -ne 1 ] || [ "${failures}" -ne 1 ] || [ "${tried}" -ne "${ALLOWED_FAILURES}" ] || [ "${secrets}" -ne 0 ]; then
    echo "FAIL: the container output holds ${result}; expected 3, 3, 1, 1, ${ALLOWED_FAILURES} and 0" >&2
    exit 1
fi
echo "OK: the container output holds ${result}"
