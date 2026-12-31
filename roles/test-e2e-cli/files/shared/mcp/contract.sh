#!/usr/bin/env bash
# Drive the MCP contract checker for one role's endpoint.
#
# It runs in the provider's own network because the endpoint is `expose:`-only:
# the service name resolves there and nowhere else. Running it on the stack
# host would reach nothing.
#
# Environment:
#   sourced from test.env.j2 by test-e2e-cli
#   MCP_DEPLOYMENT_MODE     compose | swarm | kubernetes
#   MCP_TEST_NETWORK        the provider's network; on kubernetes, whose networks
#                           no host joins, the pods that serve the endpoint, as
#                           <role>/<service>
#   MCP_TEST_IMAGE          compose and swarm: the image with python3 to run it in
set -euo pipefail

: "${MCP_DEPLOYMENT_MODE:?}"
: "${MCP_TEST_NETWORK:?}"
: "${MCP_TEST_IMAGE:?}"
: "${MCP_URL:?}"
: "${MCP_TRANSPORT:?}"
: "${MCP_AUTH_HEADER:?}"
: "${MCP_EXPECTED_TOOLS:?}"
: "${MCP_UPSTREAM_SERVES:?}"
: "${MCP_READ_ARGUMENTS:?}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MCP_PATH_KEY MCP_AUTH_HEADER MCP_BASE_AUTH_HEADER MCP_CORRELATION_ID

runner=(container run --rm -i --network "${MCP_TEST_NETWORK}")
place="${MCP_TEST_IMAGE}"
if [[ "${MCP_DEPLOYMENT_MODE}" == "kubernetes" ]]; then
    runner=(container exec -i)
    place="${MCP_TEST_NETWORK}"
fi

"${runner[@]}" \
    -e "MCP_URL=${MCP_URL}" \
    -e "MCP_TRANSPORT=${MCP_TRANSPORT}" \
    -e MCP_PATH_KEY \
    -e MCP_AUTH_HEADER \
    -e MCP_BASE_AUTH_HEADER \
    -e MCP_CORRELATION_ID \
    -e "MCP_EXPECTED_TOOLS=${MCP_EXPECTED_TOOLS}" \
    -e "MCP_UPSTREAM_SERVES=${MCP_UPSTREAM_SERVES}" \
    -e "MCP_READ_TOOL=${MCP_READ_TOOL}" \
    -e "MCP_READ_ARGUMENTS=${MCP_READ_ARGUMENTS}" \
    -e "MCP_HOST_HEADER=${MCP_HOST_HEADER}" \
    "${place}" \
    python3 - <"${here}/contract.py"
