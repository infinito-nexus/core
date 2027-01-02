#!/usr/bin/env bash
# CLI test for web-app-gitea: a crowd of visitors slows down neither git, feeds
# nor a signed-in person, and the MCP endpoint honours its declared contract.
#
# Env (templates/test.env.j2):
#   GITEA_TEST_IS_STACK_HOST  true on the one host of a deploy that sends the
#                             crowd, since every host shares the limit
set -euo pipefail

: "${GITEA_TEST_IS_STACK_HOST:?}"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${GITEA_TEST_IS_STACK_HOST}" == "true" ]]; then
    python3 "${here}/crawlers.py"
fi
bash "${here}/shared/mcp/run.sh"
