#!/usr/bin/env bash
# CLI test for web-app-wordpress: the MCP endpoint honours its declared contract, the log names a refused sign-in.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "${here}/shared/mcp/run.sh"
bash "${here}/signin_log.sh"
