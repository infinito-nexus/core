#!/usr/bin/env bash
set -euo pipefail

: "${MCP_CLIENT_ENABLED:?}"
: "${MCP_CLIENT_CONTAINER:?}"
: "${MCP_CLIENT_ID:?}"
: "${MCP_CLIENT_ENDPOINTS:?}"
: "${MCP_CLIENT_PROBE_IMAGE:?}"
: "${MCP_CLIENT_DEADLINE_SECONDS:?}"

SLEEP_SECONDS=5

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${MCP_CLIENT_ENABLED}" != "true" ]]; then
    echo "SKIP: MCP is switched off in this round"
    exit 0
fi

: "${MCP_CLIENT_ADMITTING:?}"

if [[ "${MCP_CLIENT_ENDPOINTS}" == "[]" ]]; then
    if [[ "${MCP_CLIENT_ADMITTING}" == "[]" ]]; then
        echo "SKIP: no deployed MCP provider admits ${MCP_CLIENT_ID}, so there is no endpoint to probe"
        exit 0
    fi
    echo "[FATAL] ${MCP_CLIENT_ID}: MCP is on and ${MCP_CLIENT_ADMITTING} admit it, but no provider endpoint was discovered; a client with an empty server list is indistinguishable from one that lost its providers" >&2
    exit 1
fi

MCP_CLIENT_NETWORKS="$(container inspect --type container "${MCP_CLIENT_CONTAINER}" --format '{{json .NetworkSettings.Networks}}')"
export MCP_CLIENT_NETWORKS

while :; do
    # Exception: the probe joins the client's network namespace instead of
    # exec'ing into it, because some client images ship neither getent nor a
    # TCP tool; sharing the namespace keeps the client's resolv.conf in the test.
    if out="$(container run --rm -i \
        --network "container:${MCP_CLIENT_CONTAINER}" \
        -e "MCP_CLIENT_ID=${MCP_CLIENT_ID}" \
        -e "MCP_CLIENT_ENDPOINTS=${MCP_CLIENT_ENDPOINTS}" \
        -e MCP_CLIENT_NETWORKS \
        "${MCP_CLIENT_PROBE_IMAGE}" \
        python3 - <"${here}/client_routing.py" 2>&1)"; then
        echo "${out}"
        break
    fi
    if [[ "${out}" == *REJECTED* || ${SECONDS} -ge ${MCP_CLIENT_DEADLINE_SECONDS} ]]; then
        echo "${out}" >&2
        exit 1
    fi
    sleep "${SLEEP_SECONDS}"
done
