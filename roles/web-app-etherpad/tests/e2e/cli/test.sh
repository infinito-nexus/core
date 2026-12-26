#!/usr/bin/env bash
set -euo pipefail

: "${ETHERPAD_ADMINISTRATOR_GROUP:?}"
: "${ETHERPAD_ADMINISTRATOR_PASSWORD:?}"
: "${ETHERPAD_ADMINISTRATOR_USERNAME:?}"
: "${ETHERPAD_CONTAINER:?}"
: "${ETHERPAD_PORT:?}"
: "${ETHERPAD_SSO_GATED:?}"
: "${ETHERPAD_SSO_PROXY_SECRET:?}"

expect_status() {
    local expected="$1" label="$2"
    shift 2
    local got
    got="$(printf '%s\n' "$@" | container exec -i "${ETHERPAD_CONTAINER}" node -e '
        const lines = require("node:fs").readFileSync(0, "utf8").split("\n").filter(Boolean);
        const headers = lines.map((line) => [line.slice(0, line.indexOf(": ")), line.slice(line.indexOf(": ") + 2)]);
        fetch(process.argv[1], {headers, signal: AbortSignal.timeout(30000)})
            .then((response) => console.log(response.status));
    ' "http://127.0.0.1:${ETHERPAD_PORT}/admin-auth/")"
    if [[ "${got}" != "${expected}" ]]; then
        echo "[FAIL] ${label}: expected HTTP ${expected}, got ${got}" >&2
        exit 1
    fi
    echo "[OK]   ${label}: HTTP ${got}"
}

basic() {
    printf 'authorization: Basic %s' "$(printf '%s:%s' "${ETHERPAD_ADMINISTRATOR_USERNAME}" "$1" | base64 -w0)"
}

forged=(
    "x-forwarded-preferred-username: ${ETHERPAD_ADMINISTRATOR_USERNAME}"
    "x-forwarded-groups: ${ETHERPAD_ADMINISTRATOR_GROUP}"
)

expect_status 401 "a request without credentials"
expect_status 401 "a forged identity without the proxy secret" "${forged[@]}"
expect_status 401 "a forged identity with a guessed proxy secret" "${forged[@]}" "x-infinito-sso-proxy: forged"
if [[ "${ETHERPAD_SSO_GATED}" == "true" ]]; then
    expect_status 200 "an administrator with the proxy secret" "${forged[@]}" "x-infinito-sso-proxy: ${ETHERPAD_SSO_PROXY_SECRET}"
else
    expect_status 401 "the proxy secret without single sign-on" "${forged[@]}" "x-infinito-sso-proxy: ${ETHERPAD_SSO_PROXY_SECRET}"
fi
expect_status 401 "the local administrator with a wrong password" "$(basic wrong)"
expect_status 200 "the local administrator at the container port" "$(basic "${ETHERPAD_ADMINISTRATOR_PASSWORD}")"

echo "ALL CHECKS PASSED"
