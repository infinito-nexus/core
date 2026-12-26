#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "${here}/sign_in_log.sh"
bash "${here}/shared/mcp/run.sh"
