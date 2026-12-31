#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
started="$(date +%s)"
bash "${here}/shared/mcp/run.sh"
bash "${here}/sign_in_log.sh" "${started}"
