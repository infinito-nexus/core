#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source <(grep -m1 '^MATOMO_PERFORMANCE_VARIANTS=' "$1")
printf '%s' "${MATOMO_PERFORMANCE_VARIANTS}"
