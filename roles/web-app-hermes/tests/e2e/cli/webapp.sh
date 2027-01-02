#!/usr/bin/env bash
# Param MCP_CLIENT_CONTAINER: addressable Hermes container
# Param WEBAPP_HOST: address of the published Webapp port on this node
# Param WEBAPP_PORT: published Webapp port on this node
# Param WEBAPP_PUBLISHED: whether the deploy mode publishes that port (compose) or must not (swarm)
# Param WEBAPP_ORIGINS: addresses a browser opens, one per network, separated by commas
set -euo pipefail

: "${MCP_CLIENT_CONTAINER:?}"
: "${WEBAPP_HOST:?}"
: "${WEBAPP_PORT:?}"
: "${WEBAPP_PUBLISHED:?}"
: "${WEBAPP_ORIGINS:?}"

START_SECONDS=300
REFUSED=7
TIMED_OUT=28
NO_REPLY=52
CUT_OFF=56
FOREIGN="https://foreign.example"
base="http://${WEBAPP_HOST}:${WEBAPP_PORT}"
write="${base}/api/webapp/socket-ticket?socket=gateway"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
IFS=',' read -r -a origins <<<"${WEBAPP_ORIGINS}"
origin="${origins[0]}"

ask() {
    local code ended=0
    : >"${work}/body"
    code="$(curl -s --connect-timeout 2 --max-time 10 \
        -H "Host: ${origin#*://}" -H "X-Forwarded-Proto: ${origin%%://*}" \
        -D "${work}/headers" -o "${work}/body" -w '%{http_code}' "$@")" || ended=$?
    case "${ended}" in
    0) printf '%s' "${code}" ;;
    "${REFUSED}" | "${TIMED_OUT}" | "${NO_REPLY}" | "${CUT_OFF}") printf '000' ;;
    *) fail "curl ended with ${ended}" ;;
    esac
}

fail() {
    echo "[FAIL] ${origin}: $1" >&2
    exit 1
}

closed() {
    case "$1" in
    000 | 301 | 302 | 303 | 307 | 308 | 401 | 403 | 5??) ;;
    *) fail "$2 answered HTTP $1 without a sign-in" ;;
    esac
    if grep -q 'id="root"' "${work}/body"; then
        fail "$2 carried the page without a sign-in"
    fi
}

sign_in() {
    local got
    got="$(container exec -i "${MCP_CLIENT_CONTAINER}" python3 - <"${here}/sign_in.py" |
        ask -H 'Content-Type: application/json' --data-binary @- "${base}/auth/password-login")"
    [[ "${got}" == "200" ]] || fail "the password sign-in answered HTTP ${got}"
    awk 'tolower($1) == "set-cookie:" { sub(/;$/, "", $2); jar = jar sep $2; sep = "; " } END { print "Cookie: " jar }' \
        "${work}/headers" >"${work}/cookie"
}

signed_in() {
    local got
    got="$(ask -H "@${work}/cookie" "${base}/api/sessions")"
    [[ "${got}" == "200" ]] || fail "the browser $1 got HTTP ${got}"
}

if [[ "${WEBAPP_PUBLISHED}" != "true" ]]; then
    got="$(ask "${base}/login")"
    [[ "${got}" == "000" ]] || fail "swarm must not publish the Webapp port, yet ${base}/login answered HTTP ${got}"
    echo "[OK]   the Webapp port is not published"
    exit 0
fi

for origin in "${origins[@]}"; do
    closed "$(ask "${base}/")" "/"
    closed "$(ask "${base}/api/sessions")" "/api/sessions"
    sign_in
    signed_in "after the sign-in"
    got="$(ask -H "@${work}/cookie" -H "Origin: ${origin}" -X POST "${write}")"
    [[ "${got}" == "200" ]] || fail "a change from the page itself answered HTTP ${got}"
    got="$(ask -H "@${work}/cookie" -H "Origin: ${FOREIGN}" -X POST "${write}")"
    [[ "${got}" == "403" ]] || fail "a change from a foreign page answered HTTP ${got}"
    echo "[OK]   ${origin} opens for the page itself and for nobody else"
done

container restart "${MCP_CLIENT_CONTAINER}" >/dev/null
deadline=$((SECONDS + START_SECONDS))
answers=0
while :; do
    got="$(ask "${base}/")"
    closed "${got}" "/ after the restart"
    [[ "${got}" == "000" ]] || answers=$((answers + 1))
    [[ "$(ask "${base}/login")" != "200" ]] || break
    [[ ${SECONDS} -lt ${deadline} ]] || fail "the Webapp did not come back within ${START_SECONDS} seconds"
    sleep 0.2
done
echo "[OK]   ${answers} answers during the start, none without a sign-in"

signed_in "that signed in before the restart"
echo "[OK]   the browser is still signed in after the restart"
