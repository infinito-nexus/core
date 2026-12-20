#!/usr/bin/env bash
# Swarm service logs need a manager. On a worker this fails closed when an
# audited call is declared, because no other node of the round reads that log.
#
# Args:
#   $1                      seconds left to wait for the record to reach the log
# Env (rendered into test.env from test-e2e-cli/templates/mcp/test.env.j2):
#   MCP_SIDECAR_SERVICE     swarm service name, or compose container name
#   MCP_DEPLOYMENT_MODE     compose | swarm
#   MCP_AUDIT_CONSUMER      the consumer the audit record must name
#   MCP_AUDIT_UI_CONSUMER   the UI whose spec called this provider, empty for none
#   MCP_READ_TOOL           the tool the contract probe called, empty for none
#   MCP_CORRELATION_ID      the X-Correlation-Id the contract probe sent (run.sh)
set -euo pipefail

budget="${1:?}"
: "${MCP_SIDECAR_SERVICE:?}"
: "${MCP_DEPLOYMENT_MODE:?}"
: "${MCP_AUDIT_CONSUMER:?}"
: "${MCP_AUDIT_UI_CONSUMER?}"
: "${MCP_READ_TOOL?}"
: "${MCP_CORRELATION_ID:?}"

SLEEP_SECONDS=5

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

sidecar_log() {
    if [[ "${MCP_DEPLOYMENT_MODE}" == "swarm" ]]; then
        container service logs --raw "${MCP_SIDECAR_SERVICE}" 2>/dev/null
    else
        container logs "${MCP_SIDECAR_SERVICE}" 2>/dev/null
    fi
}

# Args:
#   $1  the consumer a record must name
#   $2  the correlation id it must carry, empty to accept any record of $1
await_record() {
    local out
    while :; do
        if out="$(sidecar_log | MCP_AUDIT_CONSUMER="$1" MCP_CORRELATION_ID="$2" python3 "${here}/audit.py" 2>&1)"; then
            echo "${out}"
            return 0
        fi
        if [[ "${out}" == *REJECTED* || ${SECONDS} -ge ${budget} ]]; then
            echo "${out}" >&2
            return 1
        fi
        sleep "${SLEEP_SECONDS}"
    done
}

if [[ -z "${MCP_READ_TOOL}" && -z "${MCP_AUDIT_UI_CONSUMER}" ]]; then
    echo "SKIP: no audited call is declared, so there is no record to check"
    exit 0
fi

if [[ "${MCP_DEPLOYMENT_MODE}" == "swarm" ]] && ! container node ls >/dev/null 2>&1; then
    echo "FAIL: this node is not a swarm manager, so the audit record of ${MCP_SIDECAR_SERVICE} cannot be read here and the audit is required" >&2
    exit 1
fi

if [[ -z "${MCP_READ_TOOL}" ]]; then
    echo "SKIP: no read probe is declared, so the contract probe made no audited call"
else
    await_record "${MCP_AUDIT_CONSUMER}" "${MCP_CORRELATION_ID}"
fi

if [[ -n "${MCP_AUDIT_UI_CONSUMER}" ]]; then
    await_record "${MCP_AUDIT_UI_CONSUMER}" ""
fi
